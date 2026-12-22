import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar, get_args, get_origin

from pydantic import BaseModel, ConfigDict

from templum.runtime.entities.author import Author

logger = logging.getLogger("templum.queries")


class Query(BaseModel):
    """A question to the product, answered by its handler without writing anything.

    A read that only filters entities is a route over their ``EntityService``.
    A read that has to work something out (match a url against rules, combine
    several entities, ask a client) is a query: the route asks it, the handler
    decides. A request that changes something, or whose answer must be kept, is
    an entity with handlers instead.
    """

    model_config = ConfigDict(frozen=True)


@dataclass(frozen=True)
class QueryContext:
    """Who asks."""

    author: Author


class QueryHandler[TQuery: Query, TResult: BaseModel](ABC):
    """Answers one kind of query; the query is the first generic parameter.

    ``run`` reads through entity services and clients and returns the answer.
    It never writes: no runs, no history, nothing to retry. It runs inside the
    request that asked it, so it must answer quickly.
    """

    query_type: ClassVar[type[Query]]

    def __init_subclass__(cls) -> None:
        super().__init_subclass__()
        for base in getattr(cls, "__orig_bases__", ()):
            origin = get_origin(base)
            if isinstance(origin, type) and issubclass(origin, QueryHandler):
                cls.query_type = get_args(base)[0]

    @abstractmethod
    async def run(self, query: TQuery, context: QueryContext) -> TResult: ...


class QueryService[TQuery: Query, TResult: BaseModel]:
    """How routes ask a query: injected as ``QueryService[Query, Result]``."""

    def __init__(self, handler: QueryHandler[TQuery, TResult]) -> None:
        self.handler = handler
        self.query_type = handler.query_type

    async def ask(self, query: TQuery, author: Author) -> TResult:
        started = time.perf_counter()
        try:
            return await self.handler.run(query, QueryContext(author=author))
        finally:
            logger.debug(
                "%s answered in %.1f ms",
                type(self.handler).__name__,
                (time.perf_counter() - started) * 1000,
            )
