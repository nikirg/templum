from templum.batteries.health.base import BaseHealthCheck
from templum.batteries.redis.client import RedisClient


class RedisHealthCheck(BaseHealthCheck):
    name = "redis"

    def __init__(self, client: RedisClient) -> None:
        self._client = client

    async def check(self) -> None:
        await self._client.redis.ping()
