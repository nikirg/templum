from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from enum import Enum
from typing import TYPE_CHECKING, Any

import asyncpg
from asyncpg.transaction import Transaction as ConnectionTransaction

from templum.batteries.postgres.metadata import sql_type
from templum.batteries.postgres.queries import (
    Condition,
    DeleteRow,
    DeleteRows,
    FindRows,
    InsertRow,
    ReplaceRow,
    SelectRow,
    ValueLocation,
)
from templum.batteries.postgres.rows import nest
from templum.runtime.storage.base import (
    AnyOf,
    BaseTransaction,
    Before,
    Column,
    ColumnType,
    Has,
    Row,
    TableSchema,
)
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

    async def get(self, table: str, row_id: str) -> Row | None:
        schema = self._schema(table)
        query = SelectRow(table=table, columns=_names(schema))
        with _conflicts():
            record = await self._connection.fetchrow(str(query), row_id)
        return dict(record) if record is not None else None

    async def insert(self, table: str, row: Row) -> None:
        schema = self._schema(table)
        query = InsertRow(table=table, columns=_names(schema))
        with _conflicts():
            inserted = await self._connection.fetchval(
                str(query), *_values(table, schema, row)
            )
        if not inserted:
            raise ValueError(f"{table} {row['id']} already exists")

    async def replace(self, table: str, row: Row) -> None:
        schema = self._schema(table)
        query = ReplaceRow(table=table, columns=_names(schema))
        with _conflicts():
            await self._connection.execute(str(query), *_values(table, schema, row))

    async def delete(self, table: str, row_id: str) -> None:
        self._schema(table)
        with _conflicts():
            await self._connection.execute(str(DeleteRow(table=table)), row_id)

    async def delete_many(self, table: str, row_ids: list[str]) -> None:
        schema = self._schema(table)
        query = DeleteRows(table=table, id_type=sql_type(schema.column("id").type))
        with _conflicts():
            await self._connection.execute(str(query), row_ids)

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
        schema = self._schema(table)
        parameters: list[Any] = []
        query = FindRows(
            table=table,
            columns=_names(schema),
            conditions=_conditions(schema, where, parameters),
            order_by=_location(schema, order_by, parameters) if order_by else None,
            descending=descending,
            limit=_parameter(parameters, limit) if limit is not None else None,
            offset=_parameter(parameters, offset) if offset else None,
        )
        with _conflicts():
            records = await self._connection.fetch(str(query), *parameters)
        return [dict(record) for record in records]

    async def count(self, table: str, where: Mapping[str, Any] | None = None) -> int:
        schema = self._schema(table)
        parameters: list[Any] = []
        query = FindRows(
            table=table,
            select="count",
            conditions=_conditions(schema, where, parameters),
        )
        with _conflicts():
            return await self._connection.fetchval(str(query), *parameters)

    async def count_by(
        self, table: str, field: str, where: Mapping[str, Any] | None = None
    ) -> dict[Any, int]:
        schema = self._schema(table)
        parameters: list[Any] = []
        query = FindRows(
            table=table,
            select="count_by",
            group_by=_location(schema, field, parameters),
            conditions=_conditions(schema, where, parameters),
        )
        with _conflicts():
            records = await self._connection.fetch(str(query), *parameters)
        return {record["value"]: record["n"] for record in records}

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

    def _schema(self, table: str) -> TableSchema:
        schema = self._database.schemas.get(table)
        if schema is None:
            raise ValueError(f"table {table} is not declared")
        return schema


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


def _names(schema: TableSchema) -> list[str]:
    return [column.name for column in schema.columns]


def _values(table: str, schema: TableSchema, row: Row) -> list[Any]:
    """The values of ``row`` in the order of the columns."""
    if unknown := sorted(row.keys() - set(_names(schema))):
        raise ValueError(f"{table} has no columns {', '.join(unknown)}")
    return [_value(column, row.get(column.name)) for column in schema.columns]


def _value(column: Column, value: Any) -> Any:
    """A value as asyncpg takes it for the column: an enum by its value."""
    if column.type is ColumnType.JSON or value is None:
        return value
    if column.array:
        return [_single_value(item) for item in value]
    return _single_value(value)


def _single_value(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


def _parameter(parameters: list[Any], value: Any) -> int:
    """Add a parameter of the query; its number."""
    parameters.append(value)
    return len(parameters)


def _location(schema: TableSchema, key: str, parameters: list[Any]) -> ValueLocation:
    """A column, or a value inside a json column for a dotted key."""
    name, _, path = key.partition(".")
    column = schema.column(name)
    if not path:
        return ValueLocation(column=name, text=column.type is ColumnType.TEXT)
    if column.type is not ColumnType.JSON:
        raise ValueError(f"{key}: {name} is not a json column")
    return ValueLocation(column=name, path=_parameter(parameters, path.split(".")))


def _conditions(
    schema: TableSchema, where: Mapping[str, Any] | None, parameters: list[Any]
) -> list[Condition]:
    """How each field of ``where`` is matched; its values go to ``parameters``."""
    conditions: list[Condition] = []
    for key, wanted in (where or {}).items():
        name, _, path = key.partition(".")
        column = schema.column(name)
        if column.type is ColumnType.JSON:
            conditions.append(_json_condition(key, wanted, parameters, schema))
            continue
        if path:
            raise ValueError(f"{key}: {name} is not a json column")
        location = ValueLocation(column=name)
        single_type = sql_type(column.type)
        if isinstance(wanted, AnyOf):
            if column.array:
                raise ValueError(f"{key}: AnyOf of lists is not supported")
            values = [_value(column, value) for value in wanted.values]
            value = _parameter(parameters, values)
            conditions.append(
                Condition(location=location, match="any", value=value, type=single_type)
            )
        elif isinstance(wanted, Has):
            if not column.array:
                raise ValueError(f"{key}: Has needs a list column")
            value = _parameter(parameters, _single_value(wanted.value))
            conditions.append(
                Condition(
                    location=location, match="holds", value=value, type=single_type
                )
            )
        elif isinstance(wanted, Before):
            value = _parameter(parameters, wanted.moment)
            conditions.append(Condition(location=location, match="before", value=value))
        elif wanted is None:
            conditions.append(Condition(location=location, match="is_null"))
        else:
            value = _parameter(parameters, _value(column, wanted))
            conditions.append(Condition(location=location, match="equals", value=value))
    return conditions


def _json_condition(
    key: str, wanted: Any, parameters: list[Any], schema: TableSchema
) -> Condition:
    """A json column or a value inside it: containment where it can, which
    uses the gin index, else a comparison of the value at the path."""
    name, _, path = key.partition(".")
    whole = ValueLocation(column=name)
    if isinstance(wanted, Before):
        raise TypeError(f"{key}: Before needs a column of moments, not json")
    if isinstance(wanted, Has):
        held = nest(path, [wanted.value]) if path else [wanted.value]
        return Condition(
            location=whole, match="contains", value=_parameter(parameters, held)
        )
    if path and not isinstance(wanted, AnyOf) and _is_single_value(wanted):
        contained = nest(path, wanted)
        return Condition(
            location=whole, match="contains", value=_parameter(parameters, contained)
        )
    location = _location(schema, key, parameters) if path else whole
    if isinstance(wanted, AnyOf):
        value = _parameter(parameters, list(wanted.values))
        return Condition(location=location, match="json_any", value=value)
    if wanted is None:
        return Condition(location=location, match="json_null")
    return Condition(
        location=location, match="json_equals", value=_parameter(parameters, wanted)
    )


def _is_single_value(value: Any) -> bool:
    return value is not None and not isinstance(
        value, dict | list | tuple | set | frozenset
    )
