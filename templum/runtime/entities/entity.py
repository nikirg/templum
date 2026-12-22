import inspect
import re
from abc import ABC, ABCMeta
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar, get_args, get_origin
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from pydantic._internal._model_construction import ModelMetaclass

from templum.runtime.entities.author import Author
from templum.runtime.entities.retention import Retention


class EntityMeta(ModelMetaclass, ABCMeta):
    # Hidden from type checkers: ty keeps checking `Entity.field` against the
    # declared fields, while at runtime the access yields the field name.
    if not TYPE_CHECKING:

        def __getattr__(cls, name):
            if name in cls.__dict__.get("__pydantic_fields__", {}):
                return name
            return super().__getattr__(name)


_CAPITAL_LETTER_INSIDE = re.compile(r"(?<!^)(?=[A-Z])")

# Filled by `Repository` on every write, never by the caller.
ENTITY_SYSTEM_FIELDS = frozenset(
    {"id", "created_at", "updated_at", "created_by", "updated_by"}
)


# Settings of an entity class; a field with one of these names would hide it.
_CLASS_SETTINGS = frozenset({"entity_name", "handlers_allowed", "retention"})


class Entity(BaseModel, ABC, metaclass=EntityMeta):
    """Anything ``Repository`` stores: a domain entity or a system entity.

    ``entity_name`` is the class name in snake case unless the class passes
    ``entity_name=``; it names the entity in runs, tables and the api.
    ``retention=`` deletes entities once they are old (``Retention``).
    """

    entity_name: ClassVar[str]
    handlers_allowed: ClassVar[bool]
    retention: ClassVar[Retention | None] = None

    id: UUID = Field(default_factory=uuid4)
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: Author | None = None
    updated_by: Author | None = None

    def __init_subclass__(
        cls,
        *,
        entity_name: str | None = None,
        retention: Retention | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init_subclass__(**kwargs)
        if retention is not None:
            cls.retention = retention
        fields = {
            name
            for name, annotation in inspect.get_annotations(cls).items()
            if get_origin(annotation) is not ClassVar and annotation is not ClassVar
        }
        if shadowing := sorted(_CLASS_SETTINGS & fields):
            raise TypeError(
                f"{cls.__name__} cannot have a field named {', '.join(shadowing)}: "
                "the name belongs to the entity class itself"
            )
        cls.entity_name = (
            entity_name or _CAPITAL_LETTER_INSIDE.sub("_", cls.__name__).lower()
        )

    @classmethod
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)
        if cls.retention is not None:
            _check_retention(cls, cls.retention)


def _check_retention(entity_type: type[Entity], retention: Retention) -> None:
    fields = entity_type.model_fields
    by = fields.get(retention.by)
    if by is None or _moment_type(by.annotation) is not datetime:
        raise TypeError(
            f"{entity_type.__name__}: retention by {retention.by!r} needs a "
            "datetime field"
        )
    if unknown := sorted(
        key for key in retention.where if key.partition(".")[0] not in fields
    ):
        raise TypeError(
            f"{entity_type.__name__}: retention where names no fields "
            f"{', '.join(unknown)}"
        )


def _moment_type(annotation: Any) -> Any:
    """``datetime`` of ``datetime`` and ``datetime | None``."""
    members = [m for m in get_args(annotation) if m is not type(None)]
    return members[0] if len(members) == 1 else annotation


class DomainEntity(Entity):
    """An entity of the product's business; handlers may react to its writes."""

    handlers_allowed: ClassVar[bool] = True


class SystemEntity(Entity):
    """An entity the runtime or a battery keeps for itself (a schedule, a user).

    Handlers may react to its writes only when the class opts in with
    ``handlers_allowed=True``.
    """

    handlers_allowed: ClassVar[bool] = False

    def __init_subclass__(
        cls, *, handlers_allowed: bool = False, **kwargs: Any
    ) -> None:
        super().__init_subclass__(**kwargs)
        cls.handlers_allowed = handlers_allowed
