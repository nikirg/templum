from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel

from templum.runtime.runs.run import RunStatus


class EntityHandlerState(BaseModel):
    """The latest run of one handler for one entity: how far the handler got
    with that entity. Updated in the transaction that changes the run."""

    entity_name: str
    entity_id: UUID
    handler_class: str
    last_run_id: UUID
    status: RunStatus
    updated_at: datetime


class ProcessingStatus(StrEnum):
    IDLE = "idle"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


class EntityProcessing(BaseModel):
    """What the handlers are doing with an entity, shown next to it.

    ``status`` sums up ``handlers``: ``processing`` while any latest run is
    queued or running, else ``failed`` when any failed or expired, else
    ``done``; ``idle`` when no handler ever ran on the entity.
    """

    status: ProcessingStatus
    handlers: dict[str, EntityHandlerState]

    @classmethod
    def of_states(cls, states: list[EntityHandlerState]) -> "EntityProcessing":
        statuses = {state.status for state in states}
        if not states:
            status = ProcessingStatus.IDLE
        elif statuses & {RunStatus.QUEUED, RunStatus.RUNNING}:
            status = ProcessingStatus.PROCESSING
        elif statuses & {RunStatus.FAILED, RunStatus.EXPIRED}:
            status = ProcessingStatus.FAILED
        else:
            status = ProcessingStatus.DONE
        return cls(
            status=status, handlers={state.handler_class: state for state in states}
        )
