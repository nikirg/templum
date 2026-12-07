import asyncio
from collections import defaultdict
from collections.abc import Mapping
from copy import deepcopy
from datetime import timedelta
from typing import Any
from uuid import UUID

from templum.runtime.runs.output import ProgressStep, RunOutputPage, RunOutputStore
from templum.runtime.storage.database import Database, Row, Transaction

_MISSING = object()


def _value_at(row: Row, path: str) -> Any:
    value: Any = row
    for part in path.split("."):
        if not isinstance(value, dict):
            return _MISSING
        value = value.get(part, _MISSING)
    return value


class MemoryDatabase(Database):
    """A database in the process memory, for tests and local runs.

    Transactions run one at a time (a single lock), so every transaction is
    serializable and checks inside one are atomic.
    """

    def __init__(self) -> None:
        super().__init__()
        self._tables: defaultdict[str, dict[str, Row]] = defaultdict(dict)
        self._lock = asyncio.Lock()

    async def _begin(self) -> Transaction:
        await self._lock.acquire()
        return MemoryTransaction(self._tables, self._lock)


class MemoryTransaction(Transaction):
    """Collects the changes and applies them to the tables on commit."""

    def __init__(
        self, tables: defaultdict[str, dict[str, Row]], lock: asyncio.Lock
    ) -> None:
        super().__init__()
        self._tables = tables
        self._lock = lock
        self._changes: dict[str, dict[str, Row | None]] = defaultdict(dict)

    def _rows(self, table: str) -> dict[str, Row]:
        rows = dict(self._tables[table])
        for row_id, row in self._changes[table].items():
            if row is None:
                rows.pop(row_id, None)
            else:
                rows[row_id] = row
        return rows

    async def get(self, table: str, row_id: str) -> Row | None:
        row = self._rows(table).get(row_id)
        return deepcopy(row) if row is not None else None

    async def insert(self, table: str, row: Row) -> None:
        if row["id"] in self._rows(table):
            raise ValueError(f"{table} {row['id']} already exists")
        self._changes[table][row["id"]] = deepcopy(row)

    async def replace(self, table: str, row: Row) -> None:
        self._changes[table][row["id"]] = deepcopy(row)

    async def delete(self, table: str, row_id: str) -> None:
        self._changes[table][row_id] = None

    async def find(
        self,
        table: str,
        where: Mapping[str, Any] | None = None,
        *,
        order_by: str | None = None,
        descending: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Row]:
        rows = [
            row
            for row in self._rows(table).values()
            if all(
                _value_at(row, path) == value for path, value in (where or {}).items()
            )
        ]
        if order_by is not None:
            rows.sort(key=lambda row: _value_at(row, order_by), reverse=descending)
        end = None if limit is None else offset + limit
        return deepcopy(rows[offset:end])

    async def commit(self) -> None:
        for table, changes in self._changes.items():
            for row_id, row in changes.items():
                if row is None:
                    self._tables[table].pop(row_id, None)
                else:
                    self._tables[table][row_id] = row
        self._lock.release()

    async def rollback(self) -> None:
        self._lock.release()


class MemoryRunOutputStore(RunOutputStore):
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
