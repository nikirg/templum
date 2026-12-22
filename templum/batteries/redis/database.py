from redis.asyncio import Redis

from templum.batteries.redis.transaction import RedisTransaction
from templum.runtime.storage.base import (
    BaseDatabase,
    BaseTransaction,
    Column,
    TableSchema,
)


class RedisDatabase(BaseDatabase):
    """Entities in Redis or a server that speaks its protocol (Valkey,
    kvrocks): for data written and read often, next to the entities and runs
    in Postgres. Takes a client made by the product, which the product also
    closes.

    A row is a JSON value under its key; the table is a sorted set of the
    ids of its rows. ``find`` and ``count`` use the indexes the table
    declares (its references, ``created_at``, the moment of its retention): a
    sorted set of ids per value of an indexed column; ``where`` on other
    columns scans the table. Rows expire after ``TableSchema.expire_after``
    (the entity's ``Retention``): ids score the moment their row expires, so
    every write drops the expired ids of the sets it changes, and a set no
    longer written to expires with its last row.

    What it does not do: serializable transactions (writes of a transaction
    are applied at once, reads lock nothing, so runs cannot live here), and
    checking references (the repository checks them at write).
    """

    serializable = False
    enforces_references = False
    expires_rows = True

    def __init__(self, client: Redis, *, key_prefix: str = "templum") -> None:
        super().__init__()
        self.client = client
        self._key_prefix = key_prefix

    def schema(self, table: str) -> TableSchema:
        schema = self.schemas.get(table)
        if schema is None:
            raise ValueError(f"table {table} is not declared")
        return schema

    def indexed_columns(self, schema: TableSchema) -> list[str]:
        return list(dict.fromkeys(name for index in schema.indexes for name in index))

    def row_key(self, table: str, row_id: str) -> str:
        return f"{self._key_prefix}:{table}:row:{row_id}"

    def rows_key(self, table: str) -> str:
        return f"{self._key_prefix}:{table}:rows"

    def index_key(self, table: str, column: Column, value: str) -> str:
        return f"{self._key_prefix}:{table}:index:{column.name}:{value}"

    async def _begin(self) -> BaseTransaction:
        return RedisTransaction(self)
