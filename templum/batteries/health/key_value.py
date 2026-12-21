from templum.batteries.health.base import BaseHealthCheck
from templum.batteries.key_value.base import BaseKeyValueStore


class KeyValueHealthCheck(BaseHealthCheck):
    """Reads a key that is never written."""

    name = "key_value"

    def __init__(self, store: BaseKeyValueStore) -> None:
        self._store = store

    async def check(self) -> None:
        await self._store.get("templum:health")
