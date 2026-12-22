from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Callable, Iterable, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, ClassVar

type Row = dict[str, Any]


class ColumnType(StrEnum):
    """What a column holds. ``JSON`` is for values with a structure of their
    own (a nested model, a dict, a union of types), never for a field that is
    a single value."""

    TEXT = "text"
    INTEGER = "integer"
    FLOAT = "float"
    DECIMAL = "decimal"
    BOOLEAN = "boolean"
    UUID = "uuid"
    TIMESTAMP = "timestamp"
    DATE = "date"
    TIME = "time"
    INTERVAL = "interval"
    BYTES = "bytes"
    JSON = "json"


@dataclass(frozen=True, slots=True)
class Column:
    """A field of a table's rows; ``array``: a list of values of ``type``."""

    name: str
    type: ColumnType
    nullable: bool = False
    array: bool = False


@dataclass(frozen=True, slots=True)
class RowReference:
    """A field of a table's rows that holds the id of a row of ``target``; it
    must name one, or be null. ``cascade``: the row goes with that one, else
    that one cannot be deleted while it is named."""

    column: str
    target: str
    cascade: bool = False


@dataclass(frozen=True, slots=True)
class TableSchema:
    """The columns of a table's rows (``id`` among them), the references they
    hold and the columns to index, one tuple per index.

    ``expire_after``: a database that expires rows itself
    (``expires_rows``) deletes a row that long after its insert, or after
    its last write with ``expire_on_update``; other databases leave it to
    retention.
    """

    columns: tuple[Column, ...]
    references: tuple[RowReference, ...] = ()
    indexes: tuple[tuple[str, ...], ...] = ()
    expire_after: timedelta | None = None
    expire_on_update: bool = False

    def column(self, name: str) -> Column:
        for column in self.columns:
            if column.name == name:
                return column
        raise ValueError(f"no column {name}")


@dataclass(frozen=True, slots=True)
class AnyOf:
    """In ``where``: the field equals one of ``values``."""

    values: tuple[Any, ...]

    def __init__(self, values: Iterable[Any]) -> None:
        object.__setattr__(self, "values", tuple(values))


@dataclass(frozen=True, slots=True)
class Has:
    """In ``where``: the field is a list holding ``value``."""

    value: Any


@dataclass(frozen=True, slots=True)
class Before:
    """In ``where``: the field is earlier than ``moment``; an empty field
    never is."""

    moment: datetime


class BaseTransaction(ABC):
    """One transaction of a ``BaseDatabase``: rows are read and written through it.

    Rows are plain dicts keyed by the columns of the table's schema, ``id``
    among them. ``where`` matches columns by equality, or by ``AnyOf`` and
    ``Has`` and ``Before``; a dotted key (``"author.run_id"``) reaches into a ``JSON``
    column. ``find`` returns rows by ``order_by``, empty values last, and rows
    equal in it (or all rows, without it) by ``id``. References declared for a table are checked when the transaction
    commits: ``ReferenceViolation`` otherwise.
    """

    def __init__(self) -> None:
        self._after_commit: list[Callable[[], None]] = []

    def after_commit(self, callback: Callable[[], None]) -> None:
        """Call ``callback`` once the transaction commits; never on rollback."""
        self._after_commit.append(callback)

    def run_after_commit_callbacks(self) -> None:
        for callback in self._after_commit:
            callback()

    @abstractmethod
    async def get(self, table: str, row_id: str) -> Row | None: ...

    @abstractmethod
    async def insert(self, table: str, row: Row) -> None: ...

    @abstractmethod
    async def replace(self, table: str, row: Row) -> None: ...

    @abstractmethod
    async def delete(self, table: str, row_id: str) -> None: ...

    @abstractmethod
    async def delete_many(self, table: str, row_ids: list[str]) -> None:
        """Delete the rows; missing ones are skipped."""

    @abstractmethod
    async def find(
        self,
        table: str,
        where: Mapping[str, Any] | None = None,
        *,
        order_by: str | None = None,
        descending: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Row]: ...

    @abstractmethod
    async def count(self, table: str, where: Mapping[str, Any] | None = None) -> int:
        """How many rows ``where`` matches."""

    @abstractmethod
    async def count_by(
        self, table: str, field: str, where: Mapping[str, Any] | None = None
    ) -> dict[Any, int]:
        """How many rows ``where`` matches for each value of ``field``; a row
        without it counts under ``None``."""

    @abstractmethod
    async def commit(self) -> None: ...

    @abstractmethod
    async def rollback(self) -> None: ...


class BaseDatabase(ABC):
    """The database of the entities and their runs.

    Transactions are implicit: ``async with database.transaction():`` opens
    one for the current task, and every read, write and nested
    ``transaction()`` inside it joins that transaction instead of opening its
    own. Outside a transaction each call runs in a transaction of its own.

    What a database guarantees: ``serializable`` — concurrent transactions
    behave as if run one after another (runs need it); ``enforces_references``
    — references between its own tables are checked at commit (else the
    repository checks them at write); ``expires_rows`` — it deletes rows
    after ``TableSchema.expire_after`` itself.
    """

    serializable: ClassVar[bool] = True
    enforces_references: ClassVar[bool] = True
    expires_rows: ClassVar[bool] = False

    def __init__(self) -> None:
        self._current: ContextVar[BaseTransaction | None] = ContextVar(
            f"templum_transaction_{id(self)}", default=None
        )
        # The schema of each table, declared by its repository or service.
        self.schemas: dict[str, TableSchema] = {}

    def declare(self, table: str, schema: TableSchema) -> None:
        """The columns of ``table`` and the references its rows hold, to be
        enforced; a table is used only once declared."""
        self.schemas[table] = schema

    @abstractmethod
    async def _begin(self) -> BaseTransaction: ...

    def current_transaction(self) -> BaseTransaction | None:
        return self._current.get()

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[BaseTransaction]:
        if (joined := self._current.get()) is not None:
            yield joined
            return
        transaction = await self._begin()
        token = self._current.set(transaction)
        try:
            yield transaction
        except BaseException:
            self._current.reset(token)
            await transaction.rollback()
            raise
        self._current.reset(token)
        await transaction.commit()
        transaction.run_after_commit_callbacks()

    async def get(self, table: str, row_id: str) -> Row | None:
        async with self.transaction() as transaction:
            return await transaction.get(table, row_id)

    async def insert(self, table: str, row: Row) -> None:
        async with self.transaction() as transaction:
            await transaction.insert(table, row)

    async def replace(self, table: str, row: Row) -> None:
        async with self.transaction() as transaction:
            await transaction.replace(table, row)

    async def delete(self, table: str, row_id: str) -> None:
        async with self.transaction() as transaction:
            await transaction.delete(table, row_id)

    async def delete_many(self, table: str, row_ids: list[str]) -> None:
        async with self.transaction() as transaction:
            await transaction.delete_many(table, row_ids)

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
        async with self.transaction() as transaction:
            return await transaction.find(
                table,
                where,
                order_by=order_by,
                descending=descending,
                limit=limit,
                offset=offset,
            )

    async def count(self, table: str, where: Mapping[str, Any] | None = None) -> int:
        async with self.transaction() as transaction:
            return await transaction.count(table, where)

    async def count_by(
        self, table: str, field: str, where: Mapping[str, Any] | None = None
    ) -> dict[Any, int]:
        async with self.transaction() as transaction:
            return await transaction.count_by(table, field, where)
