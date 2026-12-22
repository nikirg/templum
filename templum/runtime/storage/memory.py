import asyncio
from collections import defaultdict
from collections.abc import Mapping
from copy import deepcopy
from datetime import datetime
from typing import Any

from templum.runtime.clock import utc_now
from templum.runtime.storage.base import (
    BaseDatabase,
    BaseTransaction,
    Row,
    TableSchema,
)
from templum.runtime.storage.errors import ReferenceViolation
from templum.runtime.storage.matching import MISSING, matches, value_at


def _id(value: Any) -> str | None:
    """A reference as the ids of rows are: a string."""
    return None if value is None else str(value)


class MemoryDatabase(BaseDatabase):
    """A database in the process memory, for tests and local runs.

    Transactions run one at a time (a single lock), so every transaction is
    serializable and checks inside one are atomic.
    """

    def __init__(self) -> None:
        super().__init__()
        self._tables: defaultdict[str, dict[str, Row]] = defaultdict(dict)
        self._lock = asyncio.Lock()

    async def _begin(self) -> BaseTransaction:
        await self._lock.acquire()
        return MemoryTransaction(self._tables, self._lock, self.schemas)


class MemoryTransaction(BaseTransaction):
    """Collects the changes and applies them to the tables on commit."""

    def __init__(
        self,
        tables: defaultdict[str, dict[str, Row]],
        lock: asyncio.Lock,
        schemas: Mapping[str, TableSchema],
    ) -> None:
        super().__init__()
        self._tables = tables
        self._lock = lock
        self._schemas = schemas
        self._changes: dict[str, dict[str, Row | None]] = defaultdict(dict)

    def _rows(self, table: str) -> dict[str, Row]:
        rows = dict(self._tables[table])
        for row_id, row in self._changes[table].items():
            if row is None:
                rows.pop(row_id, None)
            else:
                rows[row_id] = row
        return rows

    async def get(self, table: str, row_id: str) -> Row | None:
        row = self._rows(table).get(row_id)
        return deepcopy(row) if row is not None else None

    async def insert(self, table: str, row: Row) -> None:
        if row["id"] in self._rows(table):
            raise ValueError(f"{table} {row['id']} already exists")
        self._changes[table][row["id"]] = deepcopy(row)

    async def replace(self, table: str, row: Row) -> None:
        self._changes[table][row["id"]] = deepcopy(row)

    async def delete(self, table: str, row_id: str) -> None:
        self._changes[table][row_id] = None

    async def delete_many(self, table: str, row_ids: list[str]) -> None:
        for row_id in row_ids:
            self._changes[table][str(row_id)] = None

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
        rows = [row for row in self._rows(table).values() if matches(row, where)]
        rows.sort(key=lambda row: str(row["id"]))
        if order_by is not None:
            rows.sort(key=lambda row: value_at(row, order_by), reverse=descending)
        end = None if limit is None else offset + limit
        return deepcopy(rows[offset:end])

    async def count(self, table: str, where: Mapping[str, Any] | None = None) -> int:
        return sum(matches(row, where) for row in self._rows(table).values())

    async def count_by(
        self, table: str, field: str, where: Mapping[str, Any] | None = None
    ) -> dict[Any, int]:
        counted: dict[Any, int] = {}
        for row in self._rows(table).values():
            if matches(row, where):
                value = value_at(row, field)
                key = None if value is MISSING else value
                counted[key] = counted.get(key, 0) + 1
        return counted

    async def commit(self) -> None:
        try:
            self._enforce_references()
        except ReferenceViolation:
            self._lock.release()
            raise
        for table, changes in self._changes.items():
            for row_id, row in changes.items():
                if row is None:
                    self._tables[table].pop(row_id, None)
                else:
                    self._tables[table][row_id] = row
        self._lock.release()

    async def rollback(self) -> None:
        self._lock.release()

    def _enforce_references(self) -> None:
        """Rows owned by a deleted one go with it; then every reference of a
        row written, or to a row deleted, must name a row that is left."""
        deleted: dict[str, set[str]] = defaultdict(set)
        for table, changes in list(self._changes.items()):
            deleted[table] |= {row_id for row_id, row in changes.items() if row is None}
        while True:
            more = False
            for table, schema in self._schemas.items():
                for reference in schema.references:
                    if not reference.cascade or not deleted[reference.target]:
                        continue
                    for row_id, row in self._rows(table).items():
                        if row_id in deleted[table]:
                            continue
                        if _id(row.get(reference.column)) in deleted[reference.target]:
                            self._changes[table][row_id] = None
                            deleted[table].add(row_id)
                            more = True
            if not more:
                break
        for table, schema in self._schemas.items():
            written = {i for i, r in self._changes[table].items() if r is not None}
            for reference in schema.references:
                if reference.target not in self._schemas:
                    continue  # in another database: the repository checks it
                left = self._rows(reference.target)
                for row_id, row in self._rows(table).items():
                    named = _id(row.get(reference.column))
                    if named is None or named in left:
                        continue
                    if row_id in written or named in deleted[reference.target]:
                        raise ReferenceViolation(
                            f"{table} {row_id}: {reference.column} names "
                            f"{reference.target} {named}, which does not exist"
                        )


class ExpiringMemoryDatabase(MemoryDatabase):
    """A stand-in for ``RedisDatabase`` in tests and local runs, as Redis
    behaves: rows expire after ``TableSchema.expire_after``, references are
    not checked, and transactions are not counted serializable.
    """

    serializable = False
    enforces_references = False
    expires_rows = True

    def __init__(self) -> None:
        super().__init__()
        self._expires_at: dict[tuple[str, str], datetime] = {}

    async def _begin(self) -> BaseTransaction:
        await self._lock.acquire()
        now = utc_now()
        for key, moment in list(self._expires_at.items()):
            if moment <= now:
                table, row_id = key
                self._tables[table].pop(row_id, None)
                del self._expires_at[key]
        return ExpiringMemoryTransaction(
            self._tables, self._lock, self.schemas, self._expires_at
        )


class ExpiringMemoryTransaction(MemoryTransaction):
    """Notes when each row it writes expires; checks no references."""

    def __init__(
        self,
        tables: defaultdict[str, dict[str, Row]],
        lock: asyncio.Lock,
        schemas: Mapping[str, TableSchema],
        expires_at: dict[tuple[str, str], datetime],
    ) -> None:
        super().__init__(tables, lock, schemas)
        self._expires_at = expires_at

    async def commit(self) -> None:
        now = utc_now()
        for table, changes in self._changes.items():
            schema = self._schemas.get(table)
            for row_id, row in changes.items():
                key = (table, row_id)
                if row is None:
                    self._expires_at.pop(key, None)
                elif (
                    schema is not None
                    and schema.expire_after is not None
                    and (key not in self._expires_at or schema.expire_on_update)
                ):
                    self._expires_at[key] = now + schema.expire_after
        await super().commit()

    def _enforce_references(self) -> None:
        pass
