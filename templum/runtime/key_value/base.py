from abc import ABC, abstractmethod
from datetime import timedelta

from pydantic import BaseModel


class BaseKeyValueStore[T: BaseModel](ABC):
    """Models of one type under string keys, for caches and the like."""

    @abstractmethod
    async def get(self, key: str) -> T | None: ...

    @abstractmethod
    async def put(self, key: str, value: T, ttl: timedelta | None = None) -> None:
        """Write the value over the previous one; it expires after ``ttl``,
        without it never."""

    @abstractmethod
    async def delete(self, key: str) -> None: ...
