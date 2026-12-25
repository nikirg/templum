from abc import ABC, abstractmethod
from uuid import UUID

from pydantic import BaseModel


class BaseRepository[T: BaseModel](ABC):
    """Reads and writes models of one type, whatever database they are in.
    Queries of the product are methods of its own repository."""

    @abstractmethod
    async def get(self, id: UUID) -> T | None: ...

    @abstractmethod
    async def get_many(self, ids: list[UUID]) -> list[T]:
        """The models found; missing ids are left out."""

    @abstractmethod
    async def get_page(self, limit: int = 100, offset: int = 0) -> list[T]: ...

    @abstractmethod
    async def create(self, item: T) -> None:
        """Raise ``ItemAlreadyExists`` when a value that must be unique is
        taken."""

    @abstractmethod
    async def update(self, item: T) -> None:
        """Write the whole item over the stored one; raise ``ItemNotFound``
        when there is none, ``ItemAlreadyExists`` as ``create`` does."""

    @abstractmethod
    async def delete(self, id: UUID) -> None:
        """Deleting a missing item does nothing."""
