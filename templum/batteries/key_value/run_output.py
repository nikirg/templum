import asyncio
import json
from datetime import timedelta
from typing import Any
from uuid import UUID

from templum.batteries.key_value.base import BaseKeyValueStore
from templum.runtime.clock import utc_now
from templum.runtime.runs.output.base import (
    BaseRunOutputStore,
    ProgressStep,
    RunOutputPage,
)


class KeyValueRunOutputStore(BaseRunOutputStore):
    """Run outputs as lists in a key-value store: one list of progress steps
    and one of stream chunks per run, each expiring ``ttl`` after its last
    append (kept for ever without one). A read with ``wait`` looks for new
    items every ``poll_interval`` until they come or the wait runs out."""

    def __init__(
        self,
        store: BaseKeyValueStore,
        *,
        ttl: timedelta | None = None,
        poll_interval: timedelta = timedelta(milliseconds=200),
        key_prefix: str = "templum:runs",
    ) -> None:
        self._store = store
        self._ttl = ttl
        self._poll_interval = poll_interval
        self._key_prefix = key_prefix

    async def append_progress_steps(
        self, run_id: UUID, steps: list[ProgressStep]
    ) -> None:
        await self._append(
            self._key(run_id, "progress_steps"),
            [step.model_dump(mode="json") for step in steps],
        )

    async def append_stream_chunks(
        self, run_id: UUID, chunks: list[dict[str, Any]]
    ) -> None:
        await self._append(self._key(run_id, "stream_chunks"), chunks)

    async def read_progress_steps(
        self, run_id: UUID, after: int, wait: timedelta | None = None
    ) -> RunOutputPage[ProgressStep]:
        items = await self._read(self._key(run_id, "progress_steps"), after, wait)
        return RunOutputPage(
            items=[ProgressStep.model_validate(item) for item in items],
            next=after + len(items),
        )

    async def read_stream_chunks(
        self, run_id: UUID, after: int, wait: timedelta | None = None
    ) -> RunOutputPage[dict[str, Any]]:
        items = await self._read(self._key(run_id, "stream_chunks"), after, wait)
        return RunOutputPage(items=items, next=after + len(items))

    async def delete_outputs(self, run_ids: list[UUID]) -> None:
        for run_id in run_ids:
            await self._store.delete(self._key(run_id, "progress_steps"))
            await self._store.delete(self._key(run_id, "stream_chunks"))

    def _key(self, run_id: UUID, output: str) -> str:
        return f"{self._key_prefix}:{run_id}:{output}"

    async def _append(self, key: str, items: list[dict[str, Any]]) -> None:
        if items:
            await self._store.append(
                key, [json.dumps(item).encode() for item in items], self._ttl
            )

    async def _read(
        self, key: str, after: int, wait: timedelta | None
    ) -> list[dict[str, Any]]:
        deadline = utc_now() + (wait or timedelta())
        while True:
            values = await self._store.read_list(key, after)
            left = deadline - utc_now()
            if values or left <= timedelta():
                return [json.loads(value) for value in values]
            await asyncio.sleep(min(left, self._poll_interval).total_seconds())
