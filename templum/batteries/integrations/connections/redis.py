from pydantic import BaseModel, SecretStr

from templum.runtime.extras import needs_extra
from templum.runtime.service import BaseService

with needs_extra("redis", "redis"):
    from redis.asyncio import Redis


class RedisConfig(BaseModel):
    """Nested in the product's settings (``REDIS: RedisConfig``), it is read
    from its env (``REDIS__URL``). kvrocks needs ``?protocol=2`` in the url."""

    URL: SecretStr = SecretStr("redis://localhost:6379/0")


class RedisClient(BaseService):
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
