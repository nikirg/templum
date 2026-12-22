from collections.abc import AsyncIterator, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any
from uuid import UUID

from templum.runtime.clock import utc_now
from templum.runtime.entities.author import Author
from templum.runtime.entities.entity import ENTITY_SYSTEM_FIELDS, Entity
from templum.runtime.entities.errors import EntityBusy, EntityNotFound
from templum.runtime.entities.owned_entities import (
    Deleted,
    delete_owned_elsewhere,
    delete_owned_elsewhere_after_commit,
    deleted_with,
    forget,
)
from templum.runtime.entities.reference_checks import (
    check_written_references,
    refuse_unkeepable_references,
)
from templum.runtime.entities.table import entity_table_schema, expires_as_rows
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

    The entity may live in another database than the runs (Redis next to
    Postgres): a write then opens the runs' transaction around its own, so
    a write that fails starts no runs, and a commit of the runs that fails
    after the write commits leaves the entity written without its runs.
    References the database does not check itself (to another database, or
    in one that checks none) are checked at write (``reference_checks``);
    entities owned by an entity of another database are deleted after it
    commits, and expire if that fails (``owned_entities``).
    """

    def __init__(
        self,
        entity_type: type[TEntity],
        database: BaseDatabase,
        run_service: RunService,
    ) -> None:
        self.entity_type = entity_type
        self.database = database
        self.run_service = run_service
        retention = entity_type.retention
        if database.expires_rows and retention and not expires_as_rows(retention):
            raise TypeError(
                f"{type(database).__name__} expires {entity_type.__name__} by "
                "itself: retention may only be by created_at or updated_at, "
                "without where and run_handlers"
            )
        database.declare(self.entity_name, entity_table_schema(entity_type))
        for other in run_service.repositories:
            refuse_unkeepable_references(self, other)
            refuse_unkeepable_references(other, self)
        run_service.register_repository(self)

    @property
    def entity_name(self) -> str:
        return self.entity_type.entity_name

    def transaction(self) -> AbstractAsyncContextManager[BaseTransaction]:
        """Join the current transaction or open one: writes inside commit or
        roll back together, across repositories of the same database. In
        another database than the runs, the runs' transaction is opened
        around it, so the runs of a write that rolls back are not kept."""
        return self._writing()

    async def get(self, entity_id: UUID) -> TEntity | None:
        row = await self.database.get(self.entity_name, str(entity_id))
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
        rows = await self.database.find(
            self.entity_name, where, order_by="created_at", limit=limit, offset=offset
        )
        return [self.entity_type.model_validate(row) for row in rows]

    async def count(self, where: Mapping[str, Any] | None = None) -> int:
        """How many entities ``where`` matches, counted by the database."""
        return await self.database.count(self.entity_name, where)

    async def count_by(
        self, field: str, where: Mapping[str, Any] | None = None
    ) -> dict[Any, int]:
        """How many entities ``where`` matches for each value of ``field``."""
        return await self.database.count_by(self.entity_name, field, where)

    @asynccontextmanager
    async def _writing(self) -> AsyncIterator[BaseTransaction]:
        """The transaction of a write: inside the runs' transaction."""
        async with (
            self.run_service.transaction(),
            self.database.transaction() as transaction,
        ):
            yield transaction

    def _in_transaction(self) -> bool:
        return self.database.current_transaction() is not None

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
        await check_written_references(self, created, None)
        async with self._writing() as transaction:
            await transaction.insert(self.entity_name, _row(created))
            runs = await self.run_service.create_runs(
                created, WriteOperation.CREATED, [], author, options or WriteOptions()
            )
        return WriteResult(item=created, runs=runs)

    async def update(
        self, entity: TEntity, author: Author, options: WriteOptions | None = None
    ) -> WriteResult[TEntity]:
        async with self._writing() as transaction:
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
            await check_written_references(self, entity, changed_fields)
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
        nested = self._in_transaction()
        async with self._writing() as transaction:
            stored = await self.get_existing(entity_id)
            await self._refuse_user_write_while_running(entity_id, author)
            owned = await deleted_with(self, [entity_id])
            await transaction.delete(self.entity_name, str(entity_id))
            runs = await self.run_service.create_runs(
                stored, WriteOperation.DELETED, [], author, options or WriteOptions()
            )
            await forget(owned)
            deleted: Deleted = [(self, [entity_id]), *owned]
            if nested:
                delete_owned_elsewhere_after_commit(transaction, deleted)
        if not nested:
            await delete_owned_elsewhere(deleted)
        return WriteResult(item=stored, runs=runs)

    async def delete_quietly(
        self,
        where: Mapping[str, Any],
        *,
        order_by: str = "created_at",
        limit: int | None = None,
        skip_busy: bool = False,
    ) -> int:
        """Delete the entities ``where`` matches (the first ``limit`` by
        ``order_by``) with what they own, without runs or write hooks; how
        many were deleted. ``skip_busy``: leave those a handler is running
        on. For retention and for entities owned by one deleted in another
        database."""
        nested = self._in_transaction()
        async with self._writing() as transaction:
            rows = await transaction.find(
                self.entity_name, where, order_by=order_by, limit=limit
            )
            ids = [row["id"] for row in rows]
            if skip_busy:
                busy = await self.run_service.entities_with_running_runs(
                    self.entity_name, ids
                )
                ids = [row_id for row_id in ids if str(row_id) not in busy]
            deleted: Deleted = [(self, ids), *await deleted_with(self, ids)]
            await transaction.delete_many(self.entity_name, ids)
            await forget(deleted)
            if nested:
                delete_owned_elsewhere_after_commit(transaction, deleted)
        if not nested:
            await delete_owned_elsewhere(deleted)
        return len(ids)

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
