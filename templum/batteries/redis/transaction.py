import json
import time
from collections import defaultdict
from collections.abc import Iterable, Mapping
from copy import deepcopy
from typing import TYPE_CHECKING, Any

from redis.exceptions import WatchError

from templum.batteries.redis.values import decode_row, encode_row, encode_value
from templum.runtime.storage.base import (
    AnyOf,
    BaseTransaction,
    Column,
    ColumnType,
    Has,
    Row,
    TableSchema,
)
from templum.runtime.storage.errors import TransactionConflict
from templum.runtime.storage.matching import MISSING, matches, value_at

if TYPE_CHECKING:
    from redis.asyncio.client import Pipeline

    from templum.batteries.redis.database import RedisDatabase

_EXPIRES_AT = "_expires_at"  # kept in each row of a table whose rows expire
_COMMIT_ATTEMPTS = 10


class RedisTransaction(BaseTransaction):
    """Collects the writes and applies them at commit, at once (MULTI/EXEC).

    Reads see the transaction's own writes, and otherwise what is in Redis
    at the moment of the read: nothing is locked, so two transactions that
    change the same row both succeed and the later one wins. The commit
    watches the rows it writes, so their indexes always follow the row that
    won.
    """

    def __init__(self, database: "RedisDatabase") -> None:
        super().__init__()
        self._database = database
        self._client = database.client
        self._changes: defaultdict[str, dict[str, Row | None]] = defaultdict(dict)

    async def get(self, table: str, row_id: str) -> Row | None:
        row_id = str(row_id)
        if row_id in self._changes[table]:
            return deepcopy(self._changes[table][row_id])
        [row] = await self._load(table, [row_id])
        return row

    async def insert(self, table: str, row: Row) -> None:
        if await self.get(table, row["id"]) is not None:
            raise ValueError(f"{table} {row['id']} already exists")
        await self.replace(table, row)

    async def replace(self, table: str, row: Row) -> None:
        encode_row(self._database.schema(table), row)  # refuses unknown columns
        self._changes[table][str(row["id"])] = deepcopy(row)

    async def delete(self, table: str, row_id: str) -> None:
        self._changes[table][str(row_id)] = None

    async def delete_many(self, table: str, row_ids: list[str]) -> None:
        for row_id in row_ids:
            await self.delete(table, row_id)

    async def find(
        self,
        table: str,
        where: Mapping[str, Any] | None = None,
        *,
        order_by: str | None = None,
        descending: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Row]:
        rows = await self._matching(table, where)
        if order_by is not None:
            rows.sort(
                key=lambda row: _order_key(value_at(row, order_by)),
                reverse=descending,
            )
        end = None if limit is None else offset + limit
        return rows[offset:end]

    async def count(self, table: str, where: Mapping[str, Any] | None = None) -> int:
        if not self._changes[table]:
            counted = await self._count_in_index(table, where or {})
            if counted is not None:
                return counted
        return len(await self._matching(table, where))

    async def count_by(
        self, table: str, field: str, where: Mapping[str, Any] | None = None
    ) -> dict[Any, int]:
        counted: dict[Any, int] = {}
        for row in await self._matching(table, where):
            value = value_at(row, field)
            key = None if value is MISSING else value
            counted[key] = counted.get(key, 0) + 1
        return counted

    async def commit(self) -> None:
        if not any(self._changes.values()):
            return
        for _ in range(_COMMIT_ATTEMPTS):
            try:
                await self._apply()
            except WatchError:
                continue  # a row changed meanwhile: write over the new one
            return
        raise TransactionConflict(
            f"rows kept changing during {_COMMIT_ATTEMPTS} attempts to commit"
        )

    async def rollback(self) -> None:
        self._changes.clear()

    async def _matching(self, table: str, where: Mapping[str, Any] | None) -> list[Row]:
        """The rows ``where`` matches, by id: rows in Redis found by an index
        when ``where`` names indexed columns (by a scan of the table
        otherwise), with this transaction's writes."""
        schema = self._database.schema(table)
        row_ids = await self._candidates(table, schema, where or {})
        rows = {
            row["id"]: row
            for row in await self._load(table, row_ids)
            if row is not None
        }
        for row_id, row in self._changes[table].items():
            if row is None:
                rows.pop(row_id, None)
            else:
                rows[row_id] = {**row, "id": row_id}
        return [rows[row_id] for row_id in sorted(rows) if matches(rows[row_id], where)]

    async def _candidates(
        self, table: str, schema: TableSchema, where: Mapping[str, Any]
    ) -> list[str]:
        """Ids of the rows that may match: those in the indexes of the
        indexed columns of ``where``, or every row of the table."""
        found: set[str] | None = None
        for key, wanted in where.items():
            index_keys = self._index_keys_of(table, schema, key, wanted)
            if index_keys is None:
                continue
            ids: set[str] = set()
            for index_key in index_keys:
                ids |= await self._live_members(schema, index_key)
            found = ids if found is None else found & ids
        if found is None:
            found = await self._live_members(schema, self._database.rows_key(table))
        return sorted(found)

    async def _count_in_index(self, table: str, where: Mapping[str, Any]) -> int | None:
        """How many rows match, counted in an index without reading them;
        ``None`` when ``where`` is more than one indexed column (or none)."""
        schema = self._database.schema(table)
        if not where:
            return await self._count_live(schema, self._database.rows_key(table))
        if len(where) != 1:
            return None
        [(key, wanted)] = where.items()
        index_keys = self._index_keys_of(table, schema, key, wanted)
        if index_keys is None or (
            isinstance(wanted, AnyOf) and schema.column(key).array
        ):
            return None  # a row holding two of the values is in two indexes
        return sum([await self._count_live(schema, k) for k in set(index_keys)])

    def _index_keys_of(
        self, table: str, schema: TableSchema, key: str, wanted: Any
    ) -> list[str] | None:
        """The index keys holding the rows whose ``key`` matches ``wanted``;
        ``None`` when no index answers that."""
        column = _indexed(self._database, schema, key)
        if column is None:
            return None
        if isinstance(wanted, AnyOf):
            values = wanted.values
        elif isinstance(wanted, Has) and column.array:
            values = (wanted.value,)
        elif not isinstance(wanted, Has) and not column.array:
            values = (wanted,)
        else:
            return None
        return [
            self._database.index_key(table, column, _single(column, value))
            for value in values
        ]

    async def _live_members(self, schema: TableSchema, key: str) -> set[str]:
        return _texts(await self._client.zrangebyscore(key, _live_from(schema), "+inf"))

    async def _count_live(self, schema: TableSchema, key: str) -> int:
        return await self._client.zcount(key, _live_from(schema), "+inf")

    async def _load(self, table: str, row_ids: list[str]) -> list[Row | None]:
        """The rows as Redis has them; ``None`` for rows gone or expired."""
        if not row_ids:
            return []
        schema = self._database.schema(table)
        stored = await self._client.mget(
            [self._database.row_key(table, row_id) for row_id in row_ids]
        )
        return [
            decode_row(schema, json.loads(text)) if text is not None else None
            for text in stored
        ]

    async def _apply(self) -> None:
        """Write the changes over the rows as they are now; ``WatchError``
        when one of them changes before the write."""
        database = self._database
        keys = [
            (table, row_id, database.row_key(table, row_id))
            for table, changes in self._changes.items()
            for row_id in changes
        ]
        async with self._client.pipeline(transaction=True) as pipeline:
            await pipeline.watch(*(key for _, _, key in keys))
            stored = await pipeline.mget([key for _, _, key in keys])
            pipeline.multi()
            now = time.time()
            touched: defaultdict[str, set[str]] = defaultdict(set)
            for (table, row_id, row_key), text in zip(keys, stored, strict=True):
                old = json.loads(text) if text is not None else None
                touched[table] |= self._write(
                    pipeline, table, row_id, row_key, old, now
                )
            for table, table_keys in touched.items():
                ttl = database.schema(table).expire_after
                if ttl is None:
                    continue
                for key in table_keys:
                    # Ids of rows expired since are dropped; a key not
                    # written to again expires with the last of its rows.
                    pipeline.zremrangebyscore(key, "-inf", now)
                    pipeline.pexpire(key, max(1, int(ttl.total_seconds() * 1000)))
            await pipeline.execute()

    def _write(
        self,
        pipeline: "Pipeline",
        table: str,
        row_id: str,
        row_key: str,
        old: dict[str, Any] | None,
        now: float,
    ) -> set[str]:
        """Queue the write of one row and of its indexes; the sets of ids
        it changed."""
        database = self._database
        schema = database.schema(table)
        rows_key = database.rows_key(table)
        old_entries = set(_index_entries(database, table, schema, old))
        row = self._changes[table][row_id]
        if row is None:
            pipeline.delete(row_key)
            pipeline.zrem(rows_key, row_id)
            for entry in old_entries:
                pipeline.zrem(entry, row_id)
            return {rows_key, *old_entries}
        data = encode_row(schema, row)
        ttl = schema.expire_after
        expires_at: float | None = None
        if ttl is not None:
            if old is None or schema.expire_on_update or _EXPIRES_AT not in old:
                expires_at = now + ttl.total_seconds()
            else:
                expires_at = old[_EXPIRES_AT]
            data[_EXPIRES_AT] = expires_at
        text = json.dumps(data)
        if expires_at is None:
            pipeline.set(row_key, text)
        else:
            pipeline.set(row_key, text, px=max(1, int((expires_at - now) * 1000)))
        score = expires_at or 0
        new_entries = set(_index_entries(database, table, schema, data))
        pipeline.zadd(rows_key, {row_id: score})
        for entry in old_entries - new_entries:
            pipeline.zrem(entry, row_id)
        for entry in new_entries:
            pipeline.zadd(entry, {row_id: score})
        return {rows_key, *old_entries, *new_entries}


def _live_from(schema: TableSchema) -> float | str:
    """The lowest score of a row not expired: ids score the moment their row
    expires, or 0 in a table whose rows do not."""
    return time.time() if schema.expire_after is not None else "-inf"


def _indexed(database: "RedisDatabase", schema: TableSchema, key: str) -> Column | None:
    if "." in key or key not in database.indexed_columns(schema):
        return None
    return schema.column(key)


def _single(column: Column, value: Any) -> str:
    """The text of one value of the column, as indexes name it."""
    single = Column(column.name, column.type)
    return json.dumps(encode_value(single, value))


def _index_entries(
    database: "RedisDatabase",
    table: str,
    schema: TableSchema,
    data: dict[str, Any] | None,
) -> Iterable[str]:
    """The index keys holding a stored row."""
    if data is None:
        return
    for name in database.indexed_columns(schema):
        column = schema.column(name)
        if column.type is ColumnType.JSON:
            continue
        values = data.get(name) if column.array else [data.get(name)]
        for value in values or ():
            yield database.index_key(table, column, json.dumps(value))


def _texts(values: Iterable[Any]) -> set[str]:
    return {value.decode() if isinstance(value, bytes) else value for value in values}


def _order_key(value: Any) -> tuple[bool, Any]:
    """Empty values last, as Postgres sorts them."""
    empty = value is None or value is MISSING
    return (empty, None if empty else value)
