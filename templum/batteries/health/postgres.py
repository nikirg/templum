from templum.batteries.health.base import BaseHealthCheck
from templum.batteries.postgres.pool import PostgresPool


class PostgresHealthCheck(BaseHealthCheck):
    name = "postgres"

    def __init__(self, pool: PostgresPool) -> None:
        self._pool = pool

    async def check(self) -> None:
        async with self._pool.connection() as connection:
            await connection.execute("SELECT 1")
