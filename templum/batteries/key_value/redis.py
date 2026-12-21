from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta

from redis.asyncio import Redis
from redis.exceptions import ResponseError

from templum.batteries.key_value.base import BaseKeyValueStore


class RedisKeyValueStore(BaseKeyValueStore):
    """Keys in Redis or a server that speaks its protocol (Valkey, kvrocks).
    Takes a client made by the product (``Redis.from_url(...)``), which the
    product also closes. kvrocks needs the client on RESP2: ``?protocol=2``
    in the url."""

    def __init__(self, client: Redis) -> None:
        self._client = client

    async def get(self, key: str) -> bytes | None:
        with _wrong_type(key):
            value = await self._client.get(key)
        return _as_bytes(value) if value is not None else None

    async def set(self, key: str, value: bytes, ttl: timedelta | None = None) -> None:
        await self._client.set(key, value, ex=ttl)

    async def delete(self, key: str) -> None:
        await self._client.delete(key)

    async def increment(
        self, key: str, amount: int = 1, ttl: timedelta | None = None
    ) -> int:
        async with self._client.pipeline(transaction=True) as pipeline:
            pipeline.incrby(key, amount)
            if ttl is not None:
                pipeline.expire(key, ttl)
            with _wrong_type(key):
                total, *_ = await pipeline.execute()
        return total

    async def append(
        self, key: str, values: list[bytes], ttl: timedelta | None = None
    ) -> int:
        if not values:
            with _wrong_type(key):
                return await self._client.llen(key)
        async with self._client.pipeline(transaction=True) as pipeline:
            pipeline.rpush(key, *values)
            if ttl is not None:
                pipeline.expire(key, ttl)
            with _wrong_type(key):
                length, *_ = await pipeline.execute()
        return length

    async def read_list(self, key: str, start: int = 0) -> list[bytes]:
        with _wrong_type(key):
            values = await self._client.lrange(key, start, -1)
        return [_as_bytes(value) for value in values]


def _as_bytes(value: bytes | str) -> bytes:
    # A client made with ``decode_responses=True`` answers with texts.
    return value.encode() if isinstance(value, str) else value


@contextmanager
def _wrong_type(key: str) -> Iterator[None]:
    """Redis answers ``WRONGTYPE`` for a key read the other way: raise
    ``TypeError`` as the other stores do."""
    try:
        yield
    except ResponseError as error:
        if "WRONGTYPE" in str(error):
            raise TypeError(f"{key!r} holds another type") from error
        raise
