import asyncio
from datetime import timedelta
from typing import Any
from uuid import UUID

from templum.batteries.postgres.database import PostgresDatabase
from templum.batteries.postgres.queries import (
    AppendOutput,
    CreateOutputIndex,
    CreateOutputTable,
    LockName,
    ReadOutput,
)
from templum.batteries.postgres.rows import decode, encode
from templum.runtime.clock import utc_now
from templum.runtime.runs.output.base import (
    BaseRunOutputStore,
    ProgressStep,
    RunOutputPage,
)

_PROGRESS_STEPS = "run_progress_steps"
_STREAM_CHUNKS = "run_stream_chunks"


class PostgresRunOutputStore(BaseRunOutputStore):
    """Run outputs as appended rows in the database of ``database``, outside
    its transactions. A read with ``wait`` looks for new rows every
    ``poll_interval`` until they come or the wait runs out."""

    def __init__(
        self,
        database: PostgresDatabase,
        *,
        poll_interval: timedelta = timedelta(milliseconds=200),
    ) -> None:
        self._database = database
        self._poll_interval = poll_interval
        self._tables_created = False

    async def append_progress_steps(
        self, run_id: UUID, steps: list[ProgressStep]
    ) -> None:
        await self._append(
            _PROGRESS_STEPS, run_id, [step.model_dump(mode="json") for step in steps]
        )

    async def append_stream_chunks(
        self, run_id: UUID, chunks: list[dict[str, Any]]
    ) -> None:
        await self._append(_STREAM_CHUNKS, run_id, chunks)

    async def read_progress_steps(
        self, run_id: UUID, after: int, wait: timedelta | None = None
    ) -> RunOutputPage[ProgressStep]:
        items = await self._read(_PROGRESS_STEPS, run_id, after, wait)
        return RunOutputPage(
            items=[ProgressStep.model_validate(item) for item in items],
            next=after + len(items),
        )

    async def read_stream_chunks(
        self, run_id: UUID, after: int, wait: timedelta | None = None
    ) -> RunOutputPage[dict[str, Any]]:
        items = await self._read(_STREAM_CHUNKS, run_id, after, wait)
        return RunOutputPage(items=items, next=after + len(items))

    async def _append(
        self, table: str, run_id: UUID, items: list[dict[str, Any]]
    ) -> None:
        if not items:
            return
        await self._create_tables()
        await self._database.pool.executemany(
            str(AppendOutput(table=table)),
            [(run_id, encode(item)) for item in items],
        )

    async def _read(
        self, table: str, run_id: UUID, after: int, wait: timedelta | None
    ) -> list[dict[str, Any]]:
        await self._create_tables()
        deadline = utc_now() + (wait or timedelta())
        while True:
            rows = await self._database.pool.fetch(
                str(ReadOutput(table=table)),
                run_id,
                after,
            )
            left = deadline - utc_now()
            if rows or left <= timedelta():
                return [decode(row["item"]) for row in rows]
            await asyncio.sleep(min(left, self._poll_interval).total_seconds())

    async def _create_tables(self) -> None:
        if self._tables_created:
            return
        async with (
            self._database.pool.acquire() as connection,
            connection.transaction(),
        ):
            await connection.execute(str(LockName()), _PROGRESS_STEPS)
            for table in (_PROGRESS_STEPS, _STREAM_CHUNKS):
                await connection.execute(str(CreateOutputTable(table=table)))
                await connection.execute(str(CreateOutputIndex(table=table)))
        self._tables_created = True
