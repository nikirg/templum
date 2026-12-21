import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel

from templum.runtime.entities.author import Author
from templum.runtime.handlers.context import Progress, RunContext
from templum.runtime.runs.output.base import (
    BaseRunOutputStore,
    ProgressStep,
    ProgressStepStatus,
)
from templum.runtime.runs.run import Run

logger = logging.getLogger("templum.runs")


class RunOutputBuffer:
    """Collects a run's progress steps and stream chunks in memory and appends
    them to ``BaseRunOutputStore`` in batches, from a background task."""

    def __init__(
        self, run_id: UUID, output_store: BaseRunOutputStore, flush_interval: timedelta
    ) -> None:
        self._run_id = run_id
        self._output_store = output_store
        self._flush_interval = flush_interval
        self._progress_steps: list[ProgressStep] = []
        self._stream_chunks: list[dict[str, Any]] = []
        self._worker: asyncio.Task[None] | None = None

    def add_progress_step(self, step: ProgressStep) -> None:
        self._progress_steps.append(step)

    def add_stream_chunk(self, chunk: dict[str, Any]) -> None:
        self._stream_chunks.append(chunk)

    def start(self) -> None:
        self._worker = asyncio.create_task(self._flush_periodically())

    async def close(self) -> None:
        """Stop the background task and append what is left."""
        if self._worker is not None:
            self._worker.cancel()
            with suppress(asyncio.CancelledError):
                await self._worker
        await self.flush()

    async def flush(self) -> None:
        steps, self._progress_steps = self._progress_steps, []
        chunks, self._stream_chunks = self._stream_chunks, []
        if steps:
            await self._output_store.append_progress_steps(self._run_id, steps)
        if chunks:
            await self._output_store.append_stream_chunks(self._run_id, chunks)

    async def _flush_periodically(self) -> None:
        while True:
            await asyncio.sleep(self._flush_interval.total_seconds())
            try:
                await self.flush()
            except Exception:
                logger.exception("appending the output of run %s failed", self._run_id)


class BufferedProgress(Progress):
    def __init__(self, buffer: RunOutputBuffer) -> None:
        self._buffer = buffer
        self._current_step_id: ContextVar[UUID | None] = ContextVar(
            "templum_progress_step", default=None
        )

    @contextmanager
    def step(
        self, name: str, description: str, payload: BaseModel | None = None
    ) -> Iterator[None]:
        step = ProgressStep(
            id=uuid4(),
            parent_id=self._current_step_id.get(),
            name=name,
            description=description,
            payload=payload.model_dump(mode="json") if payload is not None else None,
            status=ProgressStepStatus.RUNNING,
        )
        self._buffer.add_progress_step(step)
        token = self._current_step_id.set(step.id)
        try:
            yield
        except BaseException:
            self._buffer.add_progress_step(
                step.model_copy(update={"status": ProgressStepStatus.FAILED})
            )
            raise
        finally:
            self._current_step_id.reset(token)
        self._buffer.add_progress_step(
            step.model_copy(update={"status": ProgressStepStatus.DONE})
        )


class ExecutionRunContext(RunContext):
    """The ``RunContext`` the runtime gives a handler it executes."""

    def __init__(
        self,
        run: Run,
        progress: Progress,
        cancel_requested: asyncio.Event,
        sleep_until: Callable[[datetime], Awaitable[None]],
    ) -> None:
        self.run_id = run.id
        self.author = Author.of_run(run.id, run.handler_class)
        self.operation = run.operation
        self.changed_fields = list(run.changed_fields)
        self.progress = progress
        self._cancel_requested = cancel_requested
        self._sleep_until = sleep_until

    @property
    def cancel_requested(self) -> bool:
        return self._cancel_requested.is_set()

    async def sleep_until(self, moment: datetime) -> None:
        await self._sleep_until(moment)
