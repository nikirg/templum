"""Values of rows as Redis keeps them: JSON, read back to the types of their
columns."""

import base64
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic_core import to_jsonable_python

from templum.runtime.storage.base import Column, ColumnType, Row, TableSchema


def encode_row(schema: TableSchema, row: Row) -> dict[str, Any]:
    if unknown := sorted(row.keys() - {column.name for column in schema.columns}):
        raise ValueError(f"no columns {', '.join(unknown)}")
    return {
        column.name: encode_value(column, row.get(column.name))
        for column in schema.columns
    }


def decode_row(schema: TableSchema, stored: dict[str, Any]) -> Row:
    return {
        column.name: decode_value(column, stored.get(column.name))
        for column in schema.columns
    }


def encode_value(column: Column, value: Any) -> Any:
    if value is None or column.type is ColumnType.JSON:
        return to_jsonable_python(value)
    if column.array:
        return [_encode_single(column.type, item) for item in value]
    return _encode_single(column.type, value)


def decode_value(column: Column, value: Any) -> Any:
    if value is None or column.type is ColumnType.JSON:
        return value
    if column.array:
        return [_decode_single(column.type, item) for item in value]
    return _decode_single(column.type, value)


def _encode_single(column_type: ColumnType, value: Any) -> Any:
    if isinstance(value, Enum):
        value = value.value
    match column_type:
        case ColumnType.DECIMAL | ColumnType.UUID:
            return str(value)
        case ColumnType.TIMESTAMP | ColumnType.DATE | ColumnType.TIME:
            return value.isoformat()
        case ColumnType.INTERVAL:
            return value.total_seconds()
        case ColumnType.BYTES:
            return base64.b64encode(value).decode()
        case _:
            return value


def _decode_single(column_type: ColumnType, value: Any) -> Any:
    match column_type:
        case ColumnType.DECIMAL:
            return Decimal(value)
        case ColumnType.UUID:
            return UUID(value)
        case ColumnType.TIMESTAMP:
            return datetime.fromisoformat(value)
        case ColumnType.DATE:
            return date.fromisoformat(value)
        case ColumnType.TIME:
            return time.fromisoformat(value)
        case ColumnType.INTERVAL:
            return timedelta(seconds=value)
        case ColumnType.BYTES:
            return base64.b64decode(value)
        case _:
            return value
