from abc import ABC, abstractmethod

from pydantic import BaseModel


class StoredFile(BaseModel):
    key: str
    size: int
    content_type: str


class BaseFileStorage(ABC):
    @abstractmethod
    async def put(self, key: str, content: bytes, content_type: str) -> StoredFile: ...

    @abstractmethod
    async def get(self, key: str) -> bytes: ...

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Delete the file; deleting a missing file does nothing."""

    @abstractmethod
    async def exists(self, key: str) -> bool: ...
