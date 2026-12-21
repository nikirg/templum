import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta

from templum.batteries.key_value.base import BaseKeyValueStore
from templum.runtime.clock import utc_now


@dataclass
class _Entry:
    value: bytes | list[bytes]
    expires_at: datetime | None


class MemoryKeyValueStore(BaseKeyValueStore):
    """Keys in the process memory, for tests and local runs."""

    def __init__(self) -> None:
        self._entries: dict[str, _Entry] = {}
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> bytes | None:
        entry = self._live(key)
        if entry is None:
            return None
        if not isinstance(entry.value, bytes):
            raise TypeError(f"{key!r} holds a list")
        return entry.value

    async def set(self, key: str, value: bytes, ttl: timedelta | None = None) -> None:
        self._entries[key] = _Entry(value, _expires_at(ttl))

    async def delete(self, key: str) -> None:
        self._entries.pop(key, None)

    async def increment(
        self, key: str, amount: int = 1, ttl: timedelta | None = None
    ) -> int:
        async with self._lock:
            current = await self.get(key)
            total = int(current or b"0") + amount
            await self.set(key, str(total).encode(), ttl)
            return total

    async def append(
        self, key: str, values: list[bytes], ttl: timedelta | None = None
    ) -> int:
        entry = self._live(key)
        current: list[bytes] = []
        if entry is not None:
            if not isinstance(entry.value, list):
                raise TypeError(f"{key!r} holds a value")
            current = entry.value
        items = [*current, *values]
        self._entries[key] = _Entry(items, _expires_at(ttl))
        return len(items)

    async def read_list(self, key: str, start: int = 0) -> list[bytes]:
        entry = self._live(key)
        if entry is None:
            return []
        if not isinstance(entry.value, list):
            raise TypeError(f"{key!r} holds a value")
        return entry.value[start:]

    def _live(self, key: str) -> _Entry | None:
        entry = self._entries.get(key)
        if entry is None or entry.expires_at is None:
            return entry
        if entry.expires_at <= utc_now():
            del self._entries[key]
            return None
        return entry


def _expires_at(ttl: timedelta | None) -> datetime | None:
    return utc_now() + ttl if ttl is not None else None
