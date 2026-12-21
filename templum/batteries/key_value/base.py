from abc import ABC, abstractmethod
from datetime import timedelta


class BaseKeyValueStore(ABC):
    """Values and lists of values under string keys, each key optionally
    expiring ``ttl`` after the write that set it.

    A key holds either a value or a list; reading it the other way raises
    ``TypeError``. For what does not belong in entities: caches, counters,
    rate limits, logs that are written often.
    """

    @abstractmethod
    async def get(self, key: str) -> bytes | None: ...

    @abstractmethod
    async def set(
        self, key: str, value: bytes, ttl: timedelta | None = None
    ) -> None: ...

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Delete the key, a value or a list; deleting a missing key does
        nothing."""

    @abstractmethod
    async def increment(
        self, key: str, amount: int = 1, ttl: timedelta | None = None
    ) -> int:
        """Add ``amount`` to the integer under the key (a missing key is 0)
        and return the sum."""

    @abstractmethod
    async def append(
        self, key: str, values: list[bytes], ttl: timedelta | None = None
    ) -> int:
        """Append to the end of the list under the key (a missing key is an
        empty list) and return its length."""

    @abstractmethod
    async def read_list(self, key: str, start: int = 0) -> list[bytes]:
        """The values of the list from position ``start`` to its end."""
