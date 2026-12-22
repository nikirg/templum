import hashlib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

import asyncpg
from asyncpg.transaction import Transaction as ConnectionTransaction

from templum.batteries.postgres.queries import (
    AddForeignKey,
    AddReferenceColumn,
    CreateReferenceIndex,
    CreateRowIndex,
    CreateRowTable,
    DeleteRow,
    FieldMatch,
    FindConstraint,
    FindRows,
    InsertRow,
    LockName,
    ReplaceRow,
    SelectRow,
)
from templum.batteries.postgres.rows import decode, encode, nest
from templum.runtime.storage.base import AnyOf, BaseTransaction, Has, Row
from templum.runtime.storage.errors import ReferenceViolation, TransactionConflict

if TYPE_CHECKING:
    from templum.batteries.postgres.database import PostgresDatabase


class PostgresTransaction(BaseTransaction):
    """One serializable transaction on a connection of the pool; the
    connection goes back to the pool on commit or rollback."""

    def __init__(
        self,
        database: "PostgresDatabase",
        connection: asyncpg.Connection,
        transaction: ConnectionTransaction,
    ) -> None:
        super().__init__()
        self._database = database
        self._connection = connection
        self._transaction = transaction
        self._creating: set[str] = set()  # tables of references created in turn

    async def get(self, table: str, row_id: str) -> Row | None:
        await self._create_table(table)
        with _conflicts():
            data = await self._connection.fetchval(str(SelectRow(table=table)), row_id)
        return decode(data) if data is not None else None

    async def insert(self, table: str, row: Row) -> None:
        await self._create_table(table)
        with _conflicts():
            inserted = await self._connection.fetchval(
                str(InsertRow(table=table)), row["id"], encode(row)
            )
        if not inserted:
            raise ValueError(f"{table} {row['id']} already exists")

    async def replace(self, table: str, row: Row) -> None:
        await self._create_table(table)
        with _conflicts():
            await self._connection.execute(
                str(ReplaceRow(table=table)), row["id"], encode(row)
            )

    async def delete(self, table: str, row_id: str) -> None:
        await self._create_table(table)
        with _conflicts():
            await self._connection.execute(str(DeleteRow(table=table)), row_id)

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
        await self._create_table(table)
        matches, parameters = _where(where)
        if order_by is not None:
            parameters.append(order_by.split("."))
        if limit is not None:
            parameters.append(limit)
        if offset:
            parameters.append(offset)
        query = FindRows(
            table=table,
            matches=matches,
            select="rows",
            order_by=order_by is not None,
            descending=descending,
            limit=limit is not None,
            offset=bool(offset),
        )
        with _conflicts():
            rows = await self._connection.fetch(str(query), *parameters)
        return [decode(row["data"]) for row in rows]

    async def count(self, table: str, where: Mapping[str, Any] | None = None) -> int:
        await self._create_table(table)
        matches, parameters = _where(where)
        query = FindRows(table=table, matches=matches, select="count")
        with _conflicts():
            return await self._connection.fetchval(str(query), *parameters)

    async def count_by(
        self, table: str, field: str, where: Mapping[str, Any] | None = None
    ) -> dict[Any, int]:
        await self._create_table(table)
        matches, parameters = _where(where)
        query = FindRows(table=table, matches=matches, select="count_by")
        with _conflicts():
            rows = await self._connection.fetch(
                str(query), field.split("."), *parameters
            )
        return {
            (decode(row["value"]) if row["value"] is not None else None): row["n"]
            for row in rows
        }

    async def commit(self) -> None:
        try:
            with _conflicts(), _references():
                await self._transaction.commit()
        finally:
            await self._database.pool.release(self._connection)

    async def rollback(self) -> None:
        try:
            await self._transaction.rollback()
        finally:
            await self._database.pool.release(self._connection)

    async def _create_table(self, table: str) -> None:
        """Create the table in this transaction when it is missing; it is
        known to exist once the transaction commits."""
        if table in self._database.created_tables or table in self._creating:
            return
        self._creating.add(table)
        with _conflicts():
            await self._connection.execute(str(LockName()), table)
            await self._connection.execute(str(CreateRowTable(table=table)))
            await self._connection.execute(str(CreateRowIndex(table=table)))
        for reference in self._database.references.get(table, ()):
            await self._create_table(reference.target)
            column = reference.column
            name = _name(table, column)
            with _conflicts():
                await self._connection.execute(
                    str(AddReferenceColumn(table=table, column=column))
                )
                await self._connection.execute(
                    str(CreateReferenceIndex(name=name, table=table, column=column))
                )
                if not await self._connection.fetchval(
                    str(FindConstraint()), f"{name}_fk"
                ):
                    await self._connection.execute(
                        str(
                            AddForeignKey(
                                name=f"{name}_fk",
                                table=table,
                                column=column,
                                target=reference.target,
                                cascade=reference.cascade,
                            )
                        )
                    )
        self.after_commit(lambda: self._database.created_tables.add(table))


@contextmanager
def _conflicts() -> Iterator[None]:
    try:
        yield
    except (
        asyncpg.SerializationError,
        asyncpg.DeadlockDetectedError,
    ) as error:
        raise TransactionConflict(str(error)) from error


@contextmanager
def _references() -> Iterator[None]:
    try:
        yield
    except asyncpg.ForeignKeyViolationError as error:
        raise ReferenceViolation(str(error)) from error


def _where(where: Mapping[str, Any] | None) -> tuple[list[FieldMatch], list[Any]]:
    """How each field of ``where`` is matched, and the parameters in order."""
    matches: list[FieldMatch] = []
    parameters: list[Any] = []
    for path, value in (where or {}).items():
        if isinstance(value, AnyOf):
            matches.append("any")
            parameters += [path.split("."), [encode(v) for v in value.values]]
        elif isinstance(value, Has):
            matches.append("contains")
            parameters.append(encode(nest(path, [value.value])))
        elif isinstance(value, dict | list | tuple | set | frozenset):
            matches.append("equals")
            parameters += [path.split("."), encode(value)]
        else:
            matches.append("contains")
            parameters.append(encode(nest(path, value)))
    return matches, parameters


def _name(table: str, column: str) -> str:
    """The name of an index or a key of a reference, within Postgres' 63 bytes."""
    name = f"{table}_{column}"
    if len(name.encode()) <= 60:
        return name
    return f"{name.encode()[:48].decode(errors='ignore')}_{hashlib.sha1(name.encode()).hexdigest()[:8]}"
