import asyncio
from collections import defaultdict
from datetime import timedelta
from typing import Any
from uuid import UUID

from templum.runtime.runs.output.base import (
    BaseRunOutputStore,
    ProgressStep,
    RunOutputPage,
)


class MemoryRunOutputStore(BaseRunOutputStore):
    """Run outputs in the process memory, for tests and local runs."""

    def __init__(self) -> None:
        self._progress_steps: defaultdict[UUID, list[ProgressStep]] = defaultdict(list)
        self._stream_chunks: defaultdict[UUID, list[dict[str, Any]]] = defaultdict(list)
        self._appended = asyncio.Condition()

    async def append_progress_steps(
        self, run_id: UUID, steps: list[ProgressStep]
    ) -> None:
        async with self._appended:
            self._progress_steps[run_id].extend(steps)
            self._appended.notify_all()

    async def append_stream_chunks(
        self, run_id: UUID, chunks: list[dict[str, Any]]
    ) -> None:
        async with self._appended:
            self._stream_chunks[run_id].extend(chunks)
            self._appended.notify_all()

    async def delete_outputs(self, run_ids: list[UUID]) -> None:
        for run_id in run_ids:
            self._progress_steps.pop(run_id, None)
            self._stream_chunks.pop(run_id, None)

    async def read_progress_steps(
        self, run_id: UUID, after: int, wait: timedelta | None = None
    ) -> RunOutputPage[ProgressStep]:
        items = await self._read(self._progress_steps[run_id], after, wait)
        return RunOutputPage(items=items, next=after + len(items))

    async def read_stream_chunks(
        self, run_id: UUID, after: int, wait: timedelta | None = None
    ) -> RunOutputPage[dict[str, Any]]:
        items = await self._read(self._stream_chunks[run_id], after, wait)
        return RunOutputPage(items=items, next=after + len(items))

    async def _read[TItem](
        self, log: list[TItem], after: int, wait: timedelta | None
    ) -> list[TItem]:
        if wait is not None and len(log) <= after:
            async with self._appended:
                try:
                    await asyncio.wait_for(
                        self._appended.wait_for(lambda: len(log) > after),
                        wait.total_seconds(),
                    )
                except TimeoutError:
                    pass
        return list(log[after:])
