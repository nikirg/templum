from templum.batteries.health.base import BaseHealthCheck
from templum.runtime.storage.base import BaseDatabase


class DatabaseHealthCheck(BaseHealthCheck):
    """Opens and commits an empty transaction."""

    name = "database"

    def __init__(self, database: BaseDatabase) -> None:
        self._database = database

    async def check(self) -> None:
        async with self._database.transaction():
            pass
