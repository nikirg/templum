import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta

from templum.batteries.integrations.connections.redis import RedisClient
from templum.batteries.integrations.locks.base import BaseLocks
from templum.batteries.integrations.locks.exceptions import LockBusy
from templum.runtime.extras import needs_extra

with needs_extra("redis", "redis"):
    from redis.exceptions import LockNotOwnedError


logger = logging.getLogger("templum.redis")


class RedisLocks(BaseLocks):
    def __init__(self, client: RedisClient) -> None:
        self._client = client

    @asynccontextmanager
    async def hold(self, name: str, ttl: timedelta) -> AsyncGenerator[None]:
        lock = self._client.redis.lock(f"locks:{name}", timeout=ttl.total_seconds())
        if not await lock.acquire(blocking=False):
            raise LockBusy(name)
        try:
            yield
        finally:
            try:
                await lock.release()
            except LockNotOwnedError:
                logger.warning(
                    "lock %s expired before the work ended: its ttl is too short", name
                )
