"""``where`` checked in Python, row by row: for databases that cannot match
in the database itself (in memory, Redis)."""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from templum.runtime.storage.base import AnyOf, Before, Has, Row

MISSING = object()


def value_at(row: Row, path: str) -> Any:
    value: Any = row
    for part in path.split("."):
        if not isinstance(value, dict):
            return MISSING
        value = value.get(part, MISSING)
    return value


def _same(value: Any, wanted: Any) -> bool:
    """Equal as Postgres compares them: an id as a UUID or as its text."""
    if isinstance(value, UUID) or isinstance(wanted, UUID):
        return str(value) == str(wanted)
    return value == wanted


def matches(row: Row, where: Mapping[str, Any] | None) -> bool:
    for path, wanted in (where or {}).items():
        value = value_at(row, path)
        if isinstance(wanted, AnyOf):
            if not any(_same(value, w) for w in wanted.values):
                return False
        elif isinstance(wanted, Has):
            held = value if isinstance(value, list | tuple) else ()
            if not any(_same(v, wanted.value) for v in held):
                return False
        elif isinstance(wanted, Before):
            if value is None or value is MISSING or not value < wanted.moment:
                return False
        elif not _same(value, wanted):
            return False
    return True
