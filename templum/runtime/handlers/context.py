from abc import ABC, abstractmethod
from contextlib import AbstractContextManager
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from templum.runtime.entities.author import Author
from templum.runtime.runs.errors import RunCancelled
from templum.runtime.runs.run import WriteOperation


class Progress(ABC):
    """Steps of the run, for clients to follow while it runs.

    A step opened inside another step's ``with`` becomes its child. Leaving the
    ``with`` marks the step ``done``; an exception marks it ``failed`` and
    propagates. ``step`` only records the change in memory and never waits: a
    background worker appends the collected changes to ``BaseRunOutputStore`` in
    batches.
    Progress is for display: the result is what ``run`` returns.
    """

    @abstractmethod
    def step(
        self, name: str, description: str, payload: BaseModel | None = None
    ) -> AbstractContextManager[None]: ...


class RunContext(ABC):
    """What every handler gets from its run, whatever the handler does.

    ``operation`` and ``changed_fields`` are the write the run reacts to (the
    fields are empty unless it is an update). ``author`` must be passed to
    every write, so the write is attributed to this run. Cancelling is cooperative: the handler checks ``cancel_requested`` (or
    calls ``raise_if_cancel_requested``) where stopping is safe.
    """

    run_id: UUID
    operation: WriteOperation
    changed_fields: list[str]
    author: Author
    progress: Progress

    @property
    @abstractmethod
    def cancel_requested(self) -> bool: ...

    def raise_if_cancel_requested(self) -> None:
        if self.cancel_requested:
            raise RunCancelled

    @abstractmethod
    async def sleep_until(self, moment: datetime) -> None:
        """Sleep until ``moment`` without holding a replica slot or locking
        the entity. Raises ``RunCancelled`` as soon as a cancel is requested."""
