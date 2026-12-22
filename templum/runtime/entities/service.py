from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from templum.runtime.entities.author import Author
from templum.runtime.entities.entity import Entity
from templum.runtime.entities.repository import Repository
from templum.runtime.entities.writes import WriteOptions, WriteResult
from templum.runtime.handlers.handler import (
    BaseEntityHandler,
    EntityHandler,
    StreamingEntityHandler,
    TransactionalEntityHandler,
)
from templum.runtime.storage.base import BaseTransaction


class EntityService[TEntity: Entity]:
    """The one way to read and write an entity, for routers and handlers alike.

    Products do not write services: what happens on a write is the entity's
    handlers. The service is created first and gets its handlers afterwards
    with ``register_handlers``, so handlers can take the services they need,
    their own entity's included.
    """

    def __init__(self, repository: Repository[TEntity]) -> None:
        self._repository = repository
        self._handlers_registered = False

    @property
    def entity_type(self) -> type[TEntity]:
        return self._repository.entity_type

    @property
    def entity_name(self) -> str:
        return self._repository.entity_name

    def register_handlers(
        self,
        *,
        transactional_handler: TransactionalEntityHandler[TEntity, Any] | None = None,
        background_handler: EntityHandler[TEntity, Any]
        | StreamingEntityHandler[TEntity, Any]
        | None = None,
    ) -> None:
        """Give the entity its handlers, once: at most one runs inside the
        write's transaction and at most one in the background after it."""
        if self._handlers_registered:
            raise ValueError(f"the handlers of {self.entity_name} are registered")
        handlers: list[BaseEntityHandler[Any]] = []
        if transactional_handler is not None:
            if not isinstance(transactional_handler, TransactionalEntityHandler):
                raise TypeError(
                    f"{type(transactional_handler).__name__} is not a "
                    "TransactionalEntityHandler"
                )
            handlers.append(transactional_handler)
        if background_handler is not None:
            if not isinstance(
                background_handler, EntityHandler | StreamingEntityHandler
            ):
                raise TypeError(
                    f"{type(background_handler).__name__} is not an EntityHandler "
                    "or a StreamingEntityHandler"
                )
            handlers.append(background_handler)
        for handler in handlers:
            if type(handler).entity_type is not self.entity_type:
                raise TypeError(
                    f"{type(handler).__name__} handles "
                    f"{type(handler).entity_type.__name__}, "
                    f"not {self.entity_type.__name__}"
                )
        self._repository.run_service.register_handlers(handlers)
        self._handlers_registered = True

    def transaction(self) -> AbstractAsyncContextManager[BaseTransaction]:
        """Join the current transaction or open one: writes inside commit or
        roll back together, across services of the same database."""
        return self._repository.transaction()

    async def get(self, entity_id: UUID) -> TEntity | None:
        return await self._repository.get(entity_id)

    async def get_existing(self, entity_id: UUID) -> TEntity:
        """The entity, or ``EntityNotFound`` (the api answers 404)."""
        return await self._repository.get_existing(entity_id)

    async def find(
        self,
        where: Mapping[str, Any] | None = None,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[TEntity]:
        """Entities whose fields equal ``where``, oldest first."""
        return await self._repository.find(where, limit=limit, offset=offset)

    async def count(self, where: Mapping[str, Any] | None = None) -> int:
        """How many entities ``where`` matches, counted by the database:
        ``AnyOf`` and ``Has`` work in it as in ``find``."""
        return await self._repository.count(where)

    async def count_by(
        self, field: str, where: Mapping[str, Any] | None = None
    ) -> dict[Any, int]:
        """How many entities ``where`` matches for each value of ``field``, in
        one query: ``{"draft": 3, "sent": 7}``."""
        return await self._repository.count_by(field, where)

    async def create(
        self, entity: TEntity, author: Author, options: WriteOptions | None = None
    ) -> WriteResult[TEntity]:
        return await self._repository.create(entity, author, options)

    async def update(
        self, entity: TEntity, author: Author, options: WriteOptions | None = None
    ) -> WriteResult[TEntity]:
        """Write the whole entity; the changed fields are found by comparing
        it with the stored one."""
        return await self._repository.update(entity, author, options)

    async def update_fields(
        self,
        entity_id: UUID,
        changes: BaseModel | Mapping[str, Any],
        author: Author,
        options: WriteOptions | None = None,
    ) -> WriteResult[TEntity]:
        """Read the current entity and write it with ``changes``, in one
        transaction. Raises ``EntityNotFound`` when it is gone."""
        if isinstance(changes, BaseModel):
            changes = changes.model_dump(exclude_unset=True)
        async with self.transaction():
            entity = await self._repository.get_existing(entity_id)
            return await self._repository.update(
                entity.model_copy(update=dict(changes)), author, options
            )

    async def delete(
        self, entity_id: UUID, author: Author, options: WriteOptions | None = None
    ) -> WriteResult[TEntity]:
        return await self._repository.delete(entity_id, author, options)
