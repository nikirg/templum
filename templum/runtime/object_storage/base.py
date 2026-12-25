from abc import ABC, abstractmethod


class BaseObjectStorage(ABC):
    """Files under string keys. An object is held in memory whole, so this is
    for documents and images, not for videos."""

    @abstractmethod
    async def put(self, key: str, content: bytes, content_type: str) -> None:
        """Write the object over the previous one."""

    @abstractmethod
    async def get(self, key: str) -> bytes:
        """Raise ``ObjectNotFound`` when there is no such object."""

    @abstractmethod
    async def exists(self, key: str) -> bool: ...

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Deleting a missing object does nothing."""
