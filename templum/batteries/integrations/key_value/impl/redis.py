from datetime import timedelta
from typing import cast

from pydantic import BaseModel

from templum.batteries.integrations.connections.redis import RedisClient
from templum.batteries.integrations.key_value.base import BaseKeyValueStore
from templum.runtime.generic_model import generic_model
from templum.runtime.stored_name import stored_name


class RedisKeyValueStore[T: BaseModel](BaseKeyValueStore[T]):
    """Models as JSON, ``RedisKeyValueStore(client, Document)``.

    A key is prefixed with the title of the model, ``documents:<key>``; two
    stores of one model would mix.
    """

    def __init__(self, client: RedisClient, model: type[T] | None = None) -> None:
        """``model`` is only for a store without a class of its own, such as
        ``class DocumentCache(RedisKeyValueStore[Document])``."""
        self._client = client
        self._model = model or cast(
            type[T], generic_model(type(self), RedisKeyValueStore)
        )
        self._prefix = stored_name(self._model)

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
        return f"{self._prefix}:{key}"
