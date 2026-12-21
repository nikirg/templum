"""Rows as ``jsonb``: values are written so that they compare and sort in
Postgres as they do in Python."""

import json
from datetime import datetime
from typing import Any

from pydantic_core import to_jsonable_python

from templum.runtime.storage.base import Row


def encode(value: Any) -> str:
    return json.dumps(value, default=_encode_value)


def decode(text: str) -> Row:
    return json.loads(text)


def nest(path: str, value: Any) -> dict[str, Any]:
    """``"author.run_id", x`` → ``{"author": {"run_id": x}}``."""
    nested: Any = value
    for part in reversed(path.split(".")):
        nested = {part: nested}
    return nested


def _encode_value(value: Any) -> Any:
    # A fixed width keeps the order of moments the order of their texts.
    if isinstance(value, datetime):
        return value.isoformat(timespec="microseconds")
    return to_jsonable_python(value)
