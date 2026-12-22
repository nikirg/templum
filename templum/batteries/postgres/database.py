import asyncpg
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import AddConstraint, CreateIndex, CreateTable

from templum.batteries.postgres.config import PostgresConfig
from templum.batteries.postgres.metadata import metadata_of
from templum.batteries.postgres.queries import FindConstraint
from templum.batteries.postgres.rows import decode, encode
from templum.batteries.postgres.transaction import PostgresTransaction
from templum.runtime.storage.base import BaseDatabase, BaseTransaction


class PostgresDatabase(BaseDatabase):
    """Entities and runs in Postgres: a table per entity (and for runs) with a
    column per field, as the table is declared; a nested model, a dict or a
    union of types is a ``jsonb`` column.

    Transactions are serializable, as in ``MemoryDatabase``, but run side by
    side: when concurrent transactions collide, Postgres refuses one of them
    and it raises ``TransactionConflict``.

    The database never changes its own schema: the product's migrations do
    (``sqlalchemy_metadata`` for Alembic). ``create_tables`` is for tests and
    local runs on an empty database.
    """

    def __init__(self, config: PostgresConfig) -> None:
        super().__init__()
        self._config = config
        self._pool: asyncpg.Pool | None = None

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
            init=_take_json_values,
        )

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def create_tables(self) -> None:
        """Create the declared tables, their indexes and keys, and the tables
        of run outputs, where missing."""
        metadata = metadata_of(self.schemas)
        dialect = postgresql.dialect()
        async with self.pool.acquire() as connection, connection.transaction():
            for table in metadata.sorted_tables:
                create = CreateTable(
                    table, include_foreign_key_constraints=[], if_not_exists=True
                )
                await connection.execute(str(create.compile(dialect=dialect)))
                for index in table.indexes:
                    create_index = CreateIndex(index, if_not_exists=True)
                    await connection.execute(str(create_index.compile(dialect=dialect)))
            for table in metadata.sorted_tables:
                for key in table.foreign_key_constraints:
                    if await connection.fetchval(str(FindConstraint()), key.name):
                        continue
                    add_key = AddConstraint(key)
                    await connection.execute(str(add_key.compile(dialect=dialect)))

    async def _begin(self) -> BaseTransaction:
        connection = await self.pool.acquire()
        try:
            transaction = connection.transaction(isolation="serializable")
            await transaction.start()
        except BaseException:
            await self.pool.release(connection)
            raise
        return PostgresTransaction(self, connection, transaction)


async def _take_json_values(connection: asyncpg.Connection) -> None:
    """``jsonb`` parameters and results are Python values, not texts."""
    await connection.set_type_codec(
        "jsonb", encoder=encode, decoder=decode, schema="pg_catalog"
    )
