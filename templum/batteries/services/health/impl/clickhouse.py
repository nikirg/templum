from templum.batteries.integrations.connections.clickhouse import ClickHouseClient
from templum.batteries.services.health.base import BaseHealthCheck


class ClickHouseHealthCheck(BaseHealthCheck):
    name = "clickhouse"

    def __init__(self, client: ClickHouseClient) -> None:
        self._client = client

    async def check(self) -> None:
        await self._client.async_client.command("SELECT 1")
