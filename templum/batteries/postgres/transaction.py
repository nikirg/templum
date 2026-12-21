from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

import asyncpg
from asyncpg.transaction import Transaction as ConnectionTransaction

from templum.batteries.postgres.queries import (
    CreateRowIndex,
    CreateRowTable,
    DeleteRow,
    FieldMatch,
    FindRows,
    InsertRow,
    LockName,
    ReplaceRow,
    SelectRow,
)
from templum.batteries.postgres.rows import decode, encode, nest
from templum.runtime.storage.base import BaseTransaction, Row
from templum.runtime.storage.errors import TransactionConflict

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
        matches: list[FieldMatch] = []
        parameters: list[Any] = []
        for path, value in (where or {}).items():
            if isinstance(value, dict | list | tuple | set | frozenset):
                matches.append("equals")
                parameters += [path.split("."), encode(value)]
            else:
                matches.append("contains")
                parameters.append(encode(nest(path, value)))
        if order_by is not None:
            parameters.append(order_by.split("."))
        if limit is not None:
            parameters.append(limit)
        if offset:
            parameters.append(offset)
        query = FindRows(
            table=table,
            matches=matches,
            order_by=order_by is not None,
            descending=descending,
            limit=limit is not None,
            offset=bool(offset),
        )
        with _conflicts():
            rows = await self._connection.fetch(str(query), *parameters)
        return [decode(row["data"]) for row in rows]

    async def commit(self) -> None:
        try:
            with _conflicts():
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
        if table in self._database.created_tables:
            return
        with _conflicts():
            await self._connection.execute(str(LockName()), table)
            await self._connection.execute(str(CreateRowTable(table=table)))
            await self._connection.execute(str(CreateRowIndex(table=table)))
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
