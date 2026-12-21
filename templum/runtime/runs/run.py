from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from templum.runtime.entities.author import Author


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    SKIPPED = "skipped"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


FINISHED_RUN_STATUSES = frozenset(
    {
        RunStatus.DONE,
        RunStatus.SKIPPED,
        RunStatus.FAILED,
        RunStatus.CANCELLED,
        RunStatus.EXPIRED,
    }
)


class WriteOperation(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
    DELETED = "deleted"


class Run(BaseModel):
    """One execution of one handler for one write of an entity: the queue item.

    Stored with the entities and created in the transaction of the write it
    reacts to. ``author`` is who made that write; when it is another run, that
    run is the parent, so the runs started by a write form a tree.
    ``entity_snapshot`` is the entity as the write left it (as it was before,
    for a delete): the input of ``run``.

    A queued run starts no earlier than ``not_before`` and ends ``expired`` if
    it has not started by ``not_after``. ``lease_until`` is set while a replica
    holds the run; a run whose lease expired was interrupted by a dead replica.
    ``sleeping_until`` is set while the handler sleeps in
    ``context.sleep_until``: a sleeping run holds no replica slot and does not
    lock its entity. ``cancel_requested`` asks a running handler to stop.
    ``result`` is set by a handler that returns. Progress steps and stream
    chunks, written as often as the handler likes, live in ``BaseRunOutputStore``.
    """

    id: UUID
    handler_class: str
    entity_name: str
    entity_id: UUID
    operation: WriteOperation
    changed_fields: list[str] = []
    entity_snapshot: dict[str, Any]
    author: Author
    status: RunStatus
    not_before: datetime | None = None
    not_after: datetime | None = None
    attempts: int = 0
    lease_until: datetime | None = None
    sleeping_until: datetime | None = None
    cancel_requested: bool = False
    cancel_requested_by: Author | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
