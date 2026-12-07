from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import ClassVar, get_args, get_origin

from pydantic import BaseModel

from templum.runtime.entities.entity import Entity
from templum.runtime.handlers.context import RunContext
from templum.runtime.runs.run import WriteOperation


class BaseEntityHandler[TEntity: Entity](ABC):
    """Runs on declared writes of one entity.

    The entity is the first generic parameter; the writes are class arguments:
    ``on_created``, ``on_updated`` (``True`` or the entity fields whose change
    triggers it, as ``(Entity.field, ...)``) and ``on_deleted``. ``run`` gets
    ``entity_snapshot``, the entity as that write left it (as it was before,
    for a delete), and its ``RunContext``. The snapshot is what
    happened, not the current state: a handler that needs the current state
    reads it.

    Runs of one handler for one entity execute strictly one after another.
    Other class arguments:
    ``max_concurrent_runs`` limits the runs of this handler running at once
    across all replicas; ``cancel_previous_runs`` makes every new run ask the
    unfinished earlier runs for the same entity to cancel, so the latest write
    wins; ``requeue_when_interrupted`` queues a run again when its replica
    died, instead of failing it (for endless runs that own something).
    """

    entity_type: ClassVar[type[Entity]]
    on_created: ClassVar[bool]
    on_updated: ClassVar[bool | tuple[str, ...]]
    on_deleted: ClassVar[bool]
    max_concurrent_runs: ClassVar[int | None]
    cancel_previous_runs: ClassVar[bool]
    requeue_when_interrupted: ClassVar[bool]

    def __init_subclass__(
        cls,
        *,
        on_created: bool = False,
        on_updated: bool | tuple[object, ...] = False,
        on_deleted: bool = False,
        max_concurrent_runs: int | None = None,
        cancel_previous_runs: bool = False,
        requeue_when_interrupted: bool = False,
    ) -> None:
        super().__init_subclass__()
        for base in getattr(cls, "__orig_bases__", ()):
            origin = get_origin(base)
            if isinstance(origin, type) and issubclass(origin, BaseEntityHandler):
                cls.entity_type = get_args(base)[0]
        cls.on_created = on_created
        # `Entity.field` is the field name at runtime; for ty it has the
        # field's type, so the tuple is typed loosely and ty still checks
        # that each field exists.
        cls.on_updated = (
            on_updated
            if isinstance(on_updated, bool)
            else tuple(str(field) for field in on_updated)
        )
        cls.on_deleted = on_deleted
        cls.max_concurrent_runs = max_concurrent_runs
        cls.cancel_previous_runs = cancel_previous_runs
        cls.requeue_when_interrupted = requeue_when_interrupted

    @classmethod
    def is_subscribed(
        cls, operation: WriteOperation, changed_fields: list[str]
    ) -> bool:
        match operation:
            case WriteOperation.CREATED:
                return cls.on_created
            case WriteOperation.DELETED:
                return cls.on_deleted
            case WriteOperation.UPDATED:
                if isinstance(cls.on_updated, tuple):
                    return bool(set(cls.on_updated) & set(changed_fields))
                return cls.on_updated


class EntityHandler[TEntity: Entity, TResult: BaseModel | None](
    BaseEntityHandler[TEntity]
):
    """A handler run in the background after the write commits; ``run``
    returns the result of the run."""

    @abstractmethod
    async def run(self, entity_snapshot: TEntity, context: RunContext) -> TResult: ...


class StreamingEntityHandler[TEntity: Entity, TChunk: BaseModel](
    BaseEntityHandler[TEntity]
):
    """A handler whose ``run`` yields chunks for clients to read while it runs.

    The runner collects the chunks and writes them to the run's stream in
    batches. A streaming run has no result: what it streams is a view of what
    it saves to entities (a streamed reply ends as a saved message).
    """

    @abstractmethod
    def run(
        self, entity_snapshot: TEntity, context: RunContext
    ) -> AsyncIterator[TChunk]: ...


class TransactionalEntityHandler[TEntity: Entity, TResult: BaseModel | None](
    BaseEntityHandler[TEntity]
):
    """A handler run inside the transaction of the write it reacts to.

    Its writes commit or roll back together with that write. Raising
    ``WriteRejected`` rejects the write (the api answers 422); any other
    exception rolls back too (500). Its run is stored already ``done`` in the
    same transaction. It cannot sleep, and calling a client inside it holds
    the transaction open while the client answers.
    """

    @abstractmethod
    async def run(self, entity_snapshot: TEntity, context: RunContext) -> TResult: ...
