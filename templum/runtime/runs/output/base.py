from abc import ABC, abstractmethod
from datetime import timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class ProgressStepStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ProgressStep(BaseModel):
    """The state of one step at one moment.

    A step is appended again on every change of its status, so the log holds
    its history; the latest entry of an ``id`` is its current state.
    """

    id: UUID
    parent_id: UUID | None
    name: str
    description: str
    payload: dict[str, Any] | None
    status: ProgressStepStatus


class RunOutputPage[TItem](BaseModel):
    """Items appended after the requested position; ``next`` is the position
    to read from next time."""

    items: list[TItem]
    next: int


class BaseRunOutputStore(ABC):
    """Append-only logs of a run's progress steps and stream chunks.

    Kept apart from ``Run``: handlers write here as often as they like, so the
    store must take frequent appends (a table of appended rows, Redis-like
    streams), while ``Run`` stays in the database of the entities. Each run has
    a single writer, so the order of a log is the order of appends. A read with
    ``wait`` blocks until new items arrive or the wait runs out.
    """

    @abstractmethod
    async def append_progress_steps(
        self, run_id: UUID, steps: list[ProgressStep]
    ) -> None: ...

    @abstractmethod
    async def append_stream_chunks(
        self, run_id: UUID, chunks: list[dict[str, Any]]
    ) -> None: ...

    @abstractmethod
    async def read_progress_steps(
        self, run_id: UUID, after: int, wait: timedelta | None = None
    ) -> RunOutputPage[ProgressStep]: ...

    @abstractmethod
    async def read_stream_chunks(
        self, run_id: UUID, after: int, wait: timedelta | None = None
    ) -> RunOutputPage[dict[str, Any]]: ...

    @abstractmethod
    async def delete_outputs(self, run_ids: list[UUID]) -> None:
        """Delete the progress steps and stream chunks of the runs."""
