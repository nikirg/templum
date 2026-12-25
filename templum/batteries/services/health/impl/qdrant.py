from templum.batteries.integrations.connections.qdrant import QdrantClient
from templum.batteries.services.health.base import BaseHealthCheck


class QdrantHealthCheck(BaseHealthCheck):
    name = "qdrant"

    def __init__(self, client: QdrantClient) -> None:
        self._client = client

    async def check(self) -> None:
        await self._client.async_client.info()
