from abc import abstractmethod
from collections.abc import Sequence

from pydantic import BaseModel

from templum.batteries.integrations.repositories.base import BaseRepository
from templum.batteries.integrations.vector_repositories.schemas import VectorMatch


class BaseVectorRepository[T: BaseModel](BaseRepository[T]):
    """A repository that also finds its models by closeness of their vectors,
    whatever database they are in. The vector is the field ``vector`` of the
    model: ``list[float]``, or a sparse one, ``dict[int, float]``, by the number
    of the dimension."""

    @abstractmethod
    async def put_many(self, items: Sequence[T]) -> None:
        """Create the items, or write them over those stored."""

    @abstractmethod
    async def search(
        self, vector: list[float] | dict[int, float], limit: int = 10
    ) -> list[VectorMatch[T]]:
        """The closest items, the best first."""
