import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, SecretStr
from pydantic_core import to_json

from templum.runtime.extras import needs_extra
from templum.runtime.service import BaseService

with needs_extra("postgres", "asyncpg"):
    import asyncpg


class PostgresConfig(BaseModel):
    """Where the database is and how many connections a replica keeps to it.
    Nested in the product's settings (``POSTGRES: PostgresConfig``), it is read
    from its env and ``.env`` files (``POSTGRES__DSN``)."""

    DSN: SecretStr = SecretStr("postgresql://localhost:5432/postgres")
    MIN_CONNECTIONS: int = Field(default=1, ge=0)
    MAX_CONNECTIONS: int = Field(default=10, ge=1)


@dataclass
class _Transaction:
    connection: Any
    task: asyncio.Task[Any] | None
    is_open: bool = True


class PostgresPool(BaseService):
    """The connections to the database, one pool for the whole app."""

    def __init__(self, config: PostgresConfig) -> None:
        self._config = config
        self._pool: asyncpg.Pool | None = None
        self._current_transaction: ContextVar[_Transaction | None] = ContextVar(
            "current_transaction", default=None
        )

    async def init(self) -> None:
        self._pool = await asyncpg.create_pool(
            self._config.DSN.get_secret_value(),
            min_size=self._config.MIN_CONNECTIONS,
            max_size=self._config.MAX_CONNECTIONS,
            init=_take_json_values,
        )

    async def dispose(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @asynccontextmanager
    async def connection(self) -> AsyncGenerator[Any]:
        """An asyncpg connection: the one of the transaction this code runs
        in, otherwise any from the pool."""
        transaction = self._current_transaction.get()
        # A task started in a transaction may outlive it.
        if transaction is not None and transaction.is_open:
            if transaction.task is not asyncio.current_task():
                raise RuntimeError(
                    "a transaction has one connection: its queries cannot run "
                    "in other tasks (asyncio.gather, create_task)"
                )
            yield transaction.connection
            return
        if self._pool is None:
            raise RuntimeError(
                "PostgresPool is not initialized: register it in the setup"
            )
        async with self._pool.acquire() as connection:
            yield connection

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[None]:
        """Everything repositories of this pool do inside is committed
        together, or not at all when an exception leaves the block. A nested
        transaction is a savepoint."""
        async with self.connection() as connection, connection.transaction():
            transaction = _Transaction(connection, asyncio.current_task())
            token = self._current_transaction.set(transaction)
            try:
                yield
            finally:
                transaction.is_open = False
                self._current_transaction.reset(token)


async def _take_json_values(connection: Any) -> None:
    """``jsonb`` parameters and results are Python values, not texts."""
    await connection.set_type_codec(
        "jsonb",
        schema="pg_catalog",
        encoder=lambda value: to_json(value).decode(),
        decoder=json.loads,
    )
