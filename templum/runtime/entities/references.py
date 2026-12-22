"""References between entities, declared on their fields.

``collection_id: Ref[Collection]`` is a ``UUID`` that must name an existing
collection; the database refuses to delete a collection still referenced.
``collection_id: OwnedBy[Collection]`` is the same, but a document goes with
its collection: deleting the collection deletes it in the same transaction,
without running its handlers. ``collection_ids: Refs[Collection]`` lists
several (a many-to-many relation); it is not enforced, only found by
``Has(id)``. Either may be optional: ``Ref[Collection] | None``.

The database checks references when a transaction commits, so a child may be
written before its parent within one. In Postgres a reference is a column of
its own with an index and a foreign key; rows written before the reference
was declared are not checked.
"""

from dataclasses import dataclass
from types import UnionType
from typing import TYPE_CHECKING, Annotated, Any, Union, get_args, get_origin
from uuid import UUID

from templum.runtime.storage.base import RowReference

if TYPE_CHECKING:
    from templum.runtime.entities.entity import Entity


@dataclass(frozen=True, slots=True)
class _To:
    """The marker a reference leaves on its field."""

    target: "type[Entity]"
    owned: bool
    many: bool


if TYPE_CHECKING:
    type Ref[T] = UUID
    type OwnedBy[T] = UUID
    type Refs[T] = tuple[UUID, ...]
else:

    class Ref:
        def __class_getitem__(cls, target: type) -> Any:
            return Annotated[UUID, _To(target, owned=False, many=False)]

    class OwnedBy:
        def __class_getitem__(cls, target: type) -> Any:
            return Annotated[UUID, _To(target, owned=True, many=False)]

    class Refs:
        def __class_getitem__(cls, target: type) -> Any:
            return Annotated[tuple[UUID, ...], _To(target, owned=False, many=True)]


@dataclass(frozen=True, slots=True)
class Reference:
    """A field of an entity that names another entity."""

    field: str
    target: "type[Entity]"
    owned: bool
    many: bool


def references_of(entity_type: "type[Entity]") -> list[Reference]:
    """The references an entity class declares on its fields."""
    found: list[Reference] = []
    for name, field in entity_type.model_fields.items():
        marker = next(
            (
                m
                for m in [*field.metadata, *_inner(field.annotation)]
                if isinstance(m, _To)
            ),
            None,
        )
        if marker is not None:
            found.append(Reference(name, marker.target, marker.owned, marker.many))
    return found


def row_references(entity_type: "type[Entity]") -> list[RowReference]:
    """What the database enforces: the references to one entity each."""
    return [
        RowReference(column=r.field, target=r.target.entity_name, cascade=r.owned)
        for r in references_of(entity_type)
        if not r.many
    ]


def _inner(annotation: Any) -> list[Any]:
    """The markers of an optional reference: ``Ref[X] | None`` keeps its
    ``Annotated`` inside the union, where pydantic leaves it."""
    if get_origin(annotation) not in (Union, UnionType):
        return []
    return [
        marker
        for argument in get_args(annotation)
        if get_origin(argument) is Annotated
        for marker in get_args(argument)[1:]
    ]
