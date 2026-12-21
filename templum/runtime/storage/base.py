from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any

type Row = dict[str, Any]


class BaseTransaction(ABC):
    """One transaction of a ``BaseDatabase``: rows are read and written through it.

    Rows are plain dicts with a string ``id``. ``where`` matches fields by
    equality; a dotted key (``"author.run_id"``) reaches into nested dicts.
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
    async def commit(self) -> None: ...

    @abstractmethod
    async def rollback(self) -> None: ...


class BaseDatabase(ABC):
    """The database of the entities and their runs.

    Transactions are implicit: ``async with database.transaction():`` opens
    one for the current task, and every read, write and nested
    ``transaction()`` inside it joins that transaction instead of opening its
    own. Outside a transaction each call runs in a transaction of its own.
    """

    def __init__(self) -> None:
        self._current: ContextVar[BaseTransaction | None] = ContextVar(
            f"templum_transaction_{id(self)}", default=None
        )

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
