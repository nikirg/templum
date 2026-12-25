from abc import ABC, abstractmethod

from templum.batteries.integrations.object_storage.schemas import StoredObject


class BaseObjectStorage(ABC):
    """Files under string keys. An object is held in memory whole, so this is
    for documents and images, not for videos."""

    @abstractmethod
    async def put(
        self, key: str, content: bytes, content_type: str | None = None
    ) -> None:
        """Write the object over the previous one."""

    @abstractmethod
    async def get(self, key: str) -> StoredObject:
        """Raise ``ObjectNotFound`` when there is no such object."""

    @abstractmethod
    async def get_range(self, key: str, start: int, end: int) -> bytes:
        """The bytes from ``start`` up to ``end``, as ``content[start:end]``.
        Raise ``ObjectNotFound``."""

    @abstractmethod
    async def exists(self, key: str) -> bool: ...

    @abstractmethod
    async def list_keys(self, prefix: str, limit: int | None = None) -> list[str]:
        """The keys that begin so, in their order."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Deleting a missing object does nothing."""

    @abstractmethod
    async def delete_under(self, prefix: str) -> None:
        """Delete every object whose key begins so; the prefix is not empty. End
        it with ``/``, or ``a`` takes ``ab`` along."""
