from redis.asyncio import Redis

from templum.batteries.redis.config import RedisConfig
from templum.runtime.dependencies.base import BaseDependency


class RedisClient(BaseDependency):
    """The connections to Redis, one client for the whole app."""

    def __init__(self, config: RedisConfig) -> None:
        self._config = config
        self._redis: Redis | None = None

    async def init(self) -> None:
        redis = Redis.from_url(self._config.URL.get_secret_value())
        try:
            await redis.ping()
        except BaseException:
            await redis.aclose()
            raise
        self._redis = redis

    async def dispose(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None

    @property
    def redis(self) -> Redis:
        """For what the stores do not do: sorted sets, streams, counters.
        Values are read as bytes."""
        if self._redis is None:
            raise RuntimeError(
                "RedisClient is not initialized: register it in the setup"
            )
        return self._redis
