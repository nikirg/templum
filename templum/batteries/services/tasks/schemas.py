from datetime import datetime
from enum import StrEnum
from typing import Any, TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from templum.runtime.clock import utc_now


class TaskStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_finished(self) -> bool:
        return self not in (TaskStatus.QUEUED, TaskStatus.RUNNING)


class Task[T: BaseModel](BaseModel):
    """What is known of one piece of work. ``body``, a model of the product,
    says what to work on. It also names the table and the queue:
    ``Task[IndexDocument]`` is stored in ``index_document_tasks``.

    Stored tasks are read with the body as it is now: a field added to it needs
    a default, any other change a migration."""

    id: UUID = Field(default_factory=uuid4)
    body: T
    status: TaskStatus = TaskStatus.QUEUED
    error: str | None = None
    crashes: int = 0
    """How many times the process running it died, since the last retry."""
    retries: int = 0
    """How many times it was asked to run again after it had finished."""
    created_by: UUID | None = None
    created_at: datetime = Field(default_factory=utc_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @classmethod
    def model_parametrized_name(cls, params: tuple[Any, ...]) -> str:
        """Pydantic names ``Task[IndexDocument]`` with it."""
        [body] = params
        if isinstance(body, TypeVar):
            return f"{body.__name__}Task"
        if not (isinstance(body, type) and issubclass(body, BaseModel)):
            raise TypeError(f"the body of a task is one model, not {body}")
        return f"{body.model_config.get('title') or body.__name__}Task"
