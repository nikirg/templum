import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta

from redis.exceptions import LockNotOwnedError

from templum.batteries.redis.client import RedisClient
from templum.runtime.locks.base import BaseLocks
from templum.runtime.locks.errors import LockBusy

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
