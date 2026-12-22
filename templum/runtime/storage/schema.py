"""Columns of a table, taken from the fields of the model its rows hold.

A field of a single value is a column of that type; a list of single values
is an array; ``X | None`` is a nullable column. A nested model, a dict or a
union of types is a ``JSON`` column: a value with a structure of its own.
"""

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from types import NoneType, UnionType
from typing import Annotated, Any, Literal, TypeAliasType, Union, get_args, get_origin
from uuid import UUID

from pydantic import BaseModel

from templum.runtime.storage.base import Column, ColumnType

# Subclasses before their bases: a bool is an int, a datetime is a date.
_SINGLE_VALUE_TYPES: tuple[tuple[type, ColumnType], ...] = (
    (bool, ColumnType.BOOLEAN),
    (int, ColumnType.INTEGER),
    (float, ColumnType.FLOAT),
    (Decimal, ColumnType.DECIMAL),
    (str, ColumnType.TEXT),
    (UUID, ColumnType.UUID),
    (datetime, ColumnType.TIMESTAMP),
    (date, ColumnType.DATE),
    (time, ColumnType.TIME),
    (timedelta, ColumnType.INTERVAL),
    (bytes, ColumnType.BYTES),
)
_LIST_TYPES = (list, tuple, set, frozenset, Sequence)


def model_columns(model_type: type[BaseModel]) -> tuple[Column, ...]:
    """A column for each field of ``model_type``."""
    return tuple(
        _column(name, field.annotation)
        for name, field in model_type.model_fields.items()
    )


def _column(name: str, annotation: Any) -> Column:
    annotation = _unwrap(annotation)
    nullable = False
    if get_origin(annotation) in (Union, UnionType):
        members = [m for m in get_args(annotation) if m is not NoneType]
        nullable = len(members) < len(get_args(annotation))
        if len(members) != 1:
            return Column(name, ColumnType.JSON, nullable)
        annotation = _unwrap(members[0])
    if (single := _single_value_type(annotation)) is not None:
        return Column(name, single, nullable)
    element = _list_element(annotation)
    if element is not None and (single := _single_value_type(element)) is not None:
        return Column(name, single, nullable, array=True)
    return Column(name, ColumnType.JSON, nullable)


def _single_value_type(annotation: Any) -> ColumnType | None:
    if get_origin(annotation) is Literal:
        return _type_of_values(get_args(annotation))
    if not isinstance(annotation, type):
        return None
    if issubclass(annotation, Enum):
        return _type_of_values([member.value for member in annotation])
    for python_type, column_type in _SINGLE_VALUE_TYPES:
        if issubclass(annotation, python_type):
            return column_type
    return None


def _type_of_values(values: Sequence[Any]) -> ColumnType | None:
    """The column type of literal or enum values, when they share one."""
    types = {_single_value_type(type(value)) for value in values}
    return types.pop() if len(types) == 1 else None


def _list_element(annotation: Any) -> Any:
    """``X`` of ``list[X]``, ``tuple[X, ...]``, ``set[X]``; else ``None``."""
    origin = get_origin(annotation)
    if origin not in _LIST_TYPES:
        return None
    arguments = get_args(annotation)
    if origin is tuple:
        return (
            _unwrap(arguments[0])
            if len(arguments) == 2 and arguments[1] is ...
            else None
        )
    return _unwrap(arguments[0]) if len(arguments) == 1 else None


def _unwrap(annotation: Any) -> Any:
    """The type under ``Annotated`` and ``type`` aliases."""
    while True:
        if isinstance(annotation, TypeAliasType):
            annotation = annotation.__value__
        elif get_origin(annotation) is Annotated:
            annotation = get_args(annotation)[0]
        else:
            return annotation
