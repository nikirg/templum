import asyncpg

from templum.batteries.postgres.config import PostgresConfig
from templum.batteries.postgres.transaction import PostgresTransaction
from templum.runtime.storage.base import BaseDatabase, BaseTransaction


class PostgresDatabase(BaseDatabase):
    """Entities and runs in Postgres: a table per entity (and for runs), each
    row a ``jsonb`` document under its ``id``.

    Transactions are serializable, as in ``MemoryDatabase``, but run side by
    side: when concurrent transactions collide, Postgres refuses one of them
    and it raises ``TransactionConflict``. A table is created when a
    transaction first touches it.
    """

    def __init__(self, config: PostgresConfig) -> None:
        super().__init__()
        self._config = config
        self._pool: asyncpg.Pool | None = None
        self.created_tables: set[str] = set()

    @property
    def pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("the database is not connected; call connect()")
        return self._pool

    async def connect(self) -> None:
        self._pool = await asyncpg.create_pool(
            self._config.DSN.get_secret_value(),
            min_size=self._config.MIN_CONNECTIONS,
            max_size=self._config.MAX_CONNECTIONS,
        )

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def _begin(self) -> BaseTransaction:
        connection = await self.pool.acquire()
        try:
            transaction = connection.transaction(isolation="serializable")
            await transaction.start()
        except BaseException:
            await self.pool.release(connection)
            raise
        return PostgresTransaction(self, connection, transaction)
