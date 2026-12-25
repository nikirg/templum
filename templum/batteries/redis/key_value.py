from datetime import timedelta
from typing import ClassVar, cast

from pydantic import BaseModel

from templum.batteries.redis.client import RedisClient
from templum.runtime.generic_model import generic_model
from templum.runtime.key_value.base import BaseKeyValueStore


class RedisKeyValueStore[T: BaseModel](BaseKeyValueStore[T]):
    """Models as JSON under ``<prefix>:<key>``::

    class DocumentCache(RedisKeyValueStore[Document]):
        prefix = "documents"
    """

    prefix: ClassVar[str]
    _model: type[T]

    def __init_subclass__(cls) -> None:
        super().__init_subclass__()
        cls._model = cast(type[T], generic_model(cls, RedisKeyValueStore))
        if not hasattr(cls, "prefix"):
            raise TypeError(f"{cls.__name__} must name its prefix")

    def __init__(self, client: RedisClient) -> None:
        self._client = client

    async def get(self, key: str) -> T | None:
        value = await self._client.redis.get(self._full_key(key))
        return None if value is None else self._model.model_validate_json(value)

    async def put(self, key: str, value: T, ttl: timedelta | None = None) -> None:
        await self._client.redis.set(
            self._full_key(key), value.model_dump_json(), px=ttl
        )

    async def delete(self, key: str) -> None:
        await self._client.redis.delete(self._full_key(key))

    def _full_key(self, key: str) -> str:
        return f"{self.prefix}:{key}"
