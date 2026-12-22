from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from typing import Any
from uuid import UUID

from templum.runtime.clock import utc_now
from templum.runtime.entities.author import Author
from templum.runtime.entities.entity import ENTITY_SYSTEM_FIELDS, Entity
from templum.runtime.entities.errors import EntityBusy, EntityNotFound
from templum.runtime.entities.references import row_references
from templum.runtime.entities.writes import WriteOptions, WriteResult
from templum.runtime.runs.run import WriteOperation
from templum.runtime.runs.service import RunService
from templum.runtime.storage.base import BaseDatabase, BaseTransaction


class Repository[TEntity: Entity]:
    """Reads and writes one entity; every write starts the runs of the handlers
    subscribed to it, in the same transaction.

    Every write takes its ``author``: a handler passes ``context.author``. A
    write by a user (any author but a run) to an entity a handler is running
    on is refused with ``EntityBusy``; runs write freely, one after another.
    ``update`` takes the whole entity and finds the changed fields itself.
    """

    def __init__(
        self,
        entity_type: type[TEntity],
        database: BaseDatabase,
        run_service: RunService,
    ) -> None:
        self.entity_type = entity_type
        self._database = database
        self.run_service = run_service
        database.declare(self.entity_name, row_references(entity_type))

    @property
    def entity_name(self) -> str:
        return self.entity_type.entity_name

    def transaction(self) -> AbstractAsyncContextManager[BaseTransaction]:
        """Join the current transaction or open one: writes inside commit or
        roll back together, across repositories of the same database."""
        return self._database.transaction()

    async def get(self, entity_id: UUID) -> TEntity | None:
        row = await self._database.get(self.entity_name, str(entity_id))
        return self.entity_type.model_validate(row) if row is not None else None

    async def get_existing(self, entity_id: UUID) -> TEntity:
        """The entity, or ``EntityNotFound``."""
        entity = await self.get(entity_id)
        if entity is None:
            raise EntityNotFound(f"{self.entity_name} {entity_id}")
        return entity

    async def find(
        self,
        where: Mapping[str, Any] | None = None,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[TEntity]:
        """Entities whose fields equal ``where``, oldest first."""
        rows = await self._database.find(
            self.entity_name, where, order_by="created_at", limit=limit, offset=offset
        )
        return [self.entity_type.model_validate(row) for row in rows]

    async def count(self, where: Mapping[str, Any] | None = None) -> int:
        """How many entities ``where`` matches, counted by the database."""
        return await self._database.count(self.entity_name, where)

    async def count_by(
        self, field: str, where: Mapping[str, Any] | None = None
    ) -> dict[Any, int]:
        """How many entities ``where`` matches for each value of ``field``."""
        return await self._database.count_by(self.entity_name, field, where)

    async def create(
        self, entity: TEntity, author: Author, options: WriteOptions | None = None
    ) -> WriteResult[TEntity]:
        now = utc_now()
        created = entity.model_copy(
            update={
                "created_at": now,
                "updated_at": now,
                "created_by": author,
                "updated_by": author,
            }
        )
        async with self._database.transaction() as transaction:
            await transaction.insert(self.entity_name, _row(created))
            runs = await self.run_service.create_runs(
                created, WriteOperation.CREATED, [], author, options or WriteOptions()
            )
        return WriteResult(item=created, runs=runs)

    async def update(
        self, entity: TEntity, author: Author, options: WriteOptions | None = None
    ) -> WriteResult[TEntity]:
        async with self._database.transaction() as transaction:
            stored = await self.get_existing(entity.id)
            changed_fields = [
                name
                for name in type(entity).model_fields
                if name not in ENTITY_SYSTEM_FIELDS
                and getattr(entity, name) != getattr(stored, name)
            ]
            if not changed_fields:
                return WriteResult(item=stored, runs=[])
            await self._refuse_user_write_while_running(entity.id, author)
            updated = entity.model_copy(
                update={
                    "created_at": stored.created_at,
                    "created_by": stored.created_by,
                    "updated_at": utc_now(),
                    "updated_by": author,
                }
            )
            await transaction.replace(self.entity_name, _row(updated))
            runs = await self.run_service.create_runs(
                updated,
                WriteOperation.UPDATED,
                changed_fields,
                author,
                options or WriteOptions(),
            )
        return WriteResult(item=updated, runs=runs)

    async def delete(
        self, entity_id: UUID, author: Author, options: WriteOptions | None = None
    ) -> WriteResult[TEntity]:
        async with self._database.transaction() as transaction:
            stored = await self.get_existing(entity_id)
            await self._refuse_user_write_while_running(entity_id, author)
            await transaction.delete(self.entity_name, str(entity_id))
            runs = await self.run_service.create_runs(
                stored, WriteOperation.DELETED, [], author, options or WriteOptions()
            )
        return WriteResult(item=stored, runs=runs)

    async def _refuse_user_write_while_running(
        self, entity_id: UUID, author: Author
    ) -> None:
        if author.run_id is not None:
            return
        if await self.run_service.entity_has_running_run(self.entity_name, entity_id):
            raise EntityBusy(
                f"{self.entity_name} {entity_id} is being processed by a handler"
            )


def _row(entity: Entity) -> dict[str, Any]:
    return {**entity.model_dump(), "id": str(entity.id)}
