import asyncio
from collections import defaultdict
from collections.abc import Mapping
from copy import deepcopy
from typing import Any
from uuid import UUID

from templum.runtime.storage.base import (
    AnyOf,
    BaseDatabase,
    BaseTransaction,
    Has,
    Row,
    RowReference,
)
from templum.runtime.storage.errors import ReferenceViolation

_MISSING = object()


def _value_at(row: Row, path: str) -> Any:
    value: Any = row
    for part in path.split("."):
        if not isinstance(value, dict):
            return _MISSING
        value = value.get(part, _MISSING)
    return value


def _id(value: Any) -> str | None:
    """A reference as the ids of rows are: a string."""
    return None if value is None else str(value)


def _same(value: Any, wanted: Any) -> bool:
    """Equal as Postgres compares them: an id as a UUID or as its text."""
    if isinstance(value, UUID) or isinstance(wanted, UUID):
        return str(value) == str(wanted)
    return value == wanted


def _matches(row: Row, where: Mapping[str, Any] | None) -> bool:
    for path, wanted in (where or {}).items():
        value = _value_at(row, path)
        if isinstance(wanted, AnyOf):
            if not any(_same(value, w) for w in wanted.values):
                return False
        elif isinstance(wanted, Has):
            held = value if isinstance(value, list | tuple) else ()
            if not any(_same(v, wanted.value) for v in held):
                return False
        elif not _same(value, wanted):
            return False
    return True


class MemoryDatabase(BaseDatabase):
    """A database in the process memory, for tests and local runs.

    Transactions run one at a time (a single lock), so every transaction is
    serializable and checks inside one are atomic.
    """

    def __init__(self) -> None:
        super().__init__()
        self._tables: defaultdict[str, dict[str, Row]] = defaultdict(dict)
        self._lock = asyncio.Lock()

    async def _begin(self) -> BaseTransaction:
        await self._lock.acquire()
        return MemoryTransaction(self._tables, self._lock, self.references)


class MemoryTransaction(BaseTransaction):
    """Collects the changes and applies them to the tables on commit."""

    def __init__(
        self,
        tables: defaultdict[str, dict[str, Row]],
        lock: asyncio.Lock,
        references: Mapping[str, tuple[RowReference, ...]],
    ) -> None:
        super().__init__()
        self._tables = tables
        self._lock = lock
        self._references = references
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
        rows = [row for row in self._rows(table).values() if _matches(row, where)]
        if order_by is not None:
            rows.sort(key=lambda row: _value_at(row, order_by), reverse=descending)
        end = None if limit is None else offset + limit
        return deepcopy(rows[offset:end])

    async def count(self, table: str, where: Mapping[str, Any] | None = None) -> int:
        return sum(_matches(row, where) for row in self._rows(table).values())

    async def count_by(
        self, table: str, field: str, where: Mapping[str, Any] | None = None
    ) -> dict[Any, int]:
        counted: dict[Any, int] = {}
        for row in self._rows(table).values():
            if _matches(row, where):
                value = _value_at(row, field)
                key = None if value is _MISSING else value
                counted[key] = counted.get(key, 0) + 1
        return counted

    async def commit(self) -> None:
        try:
            self._enforce_references()
        except ReferenceViolation:
            self._lock.release()
            raise
        for table, changes in self._changes.items():
            for row_id, row in changes.items():
                if row is None:
                    self._tables[table].pop(row_id, None)
                else:
                    self._tables[table][row_id] = row
        self._lock.release()

    async def rollback(self) -> None:
        self._lock.release()

    def _enforce_references(self) -> None:
        """Rows owned by a deleted one go with it; then every reference of a
        row written, or to a row deleted, must name a row that is left."""
        deleted: dict[str, set[str]] = defaultdict(set)
        for table, changes in list(self._changes.items()):
            deleted[table] |= {row_id for row_id, row in changes.items() if row is None}
        while True:
            more = False
            for table, references in self._references.items():
                for reference in references:
                    if not reference.cascade or not deleted[reference.target]:
                        continue
                    for row_id, row in self._rows(table).items():
                        if row_id in deleted[table]:
                            continue
                        if _id(row.get(reference.column)) in deleted[reference.target]:
                            self._changes[table][row_id] = None
                            deleted[table].add(row_id)
                            more = True
            if not more:
                break
        for table, references in self._references.items():
            written = {i for i, r in self._changes[table].items() if r is not None}
            for reference in references:
                left = self._rows(reference.target)
                for row_id, row in self._rows(table).items():
                    named = _id(row.get(reference.column))
                    if named is None or named in left:
                        continue
                    if row_id in written or named in deleted[reference.target]:
                        raise ReferenceViolation(
                            f"{table} {row_id}: {reference.column} names "
                            f"{reference.target} {named}, which does not exist"
                        )
