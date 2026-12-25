from abc import ABC, abstractmethod
from collections.abc import Sequence

from pydantic import BaseModel


class BaseAnalyticsRepository[T: BaseModel](ABC):
    """Adds models of one type to a storage made for sums over millions of
    them (OLAP). It is no ``BaseRepository``: nothing is read by id, changed or
    checked to be unique. Every report is a method of the product's own
    repository, with a query and a model of its own."""

    @abstractmethod
    async def add_many(self, items: Sequence[T]) -> None:
        """Many at once: such storages are slow to take items one by one. The
        same items added again are there twice."""
