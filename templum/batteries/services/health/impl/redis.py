from templum.batteries.integrations.connections.redis import RedisClient
from templum.batteries.services.health.base import BaseHealthCheck


class RedisHealthCheck(BaseHealthCheck):
    name = "redis"

    def __init__(self, client: RedisClient) -> None:
        self._client = client

    async def check(self) -> None:
        await self._client.redis.ping()
