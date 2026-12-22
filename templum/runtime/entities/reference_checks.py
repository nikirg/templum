"""References a database does not check by itself — to an entity in another
database, or in a database that checks none — checked by the repository."""

from typing import TYPE_CHECKING, Any

from templum.runtime.entities.entity import Entity
from templum.runtime.entities.references import references_of
from templum.runtime.storage.errors import ReferenceViolation

if TYPE_CHECKING:
    from templum.runtime.entities.repository import Repository


def database_enforces(child: "Repository[Any]", parent: "Repository[Any]") -> bool:
    """Whether the database checks the child's references to the parent."""
    return child.database is parent.database and child.database.enforces_references


def refuse_unkeepable_references(
    child: "Repository[Any]", parent: "Repository[Any]"
) -> None:
    """``TypeError`` for references the databases cannot keep: to an entity
    that expires from one that stays, or owned without a retention to clean
    up what a failed delete of the owned entities leaves."""
    for reference in references_of(child.entity_type):
        if reference.target.entity_name != parent.entity_name or database_enforces(
            child, parent
        ):
            continue
        if parent.database.expires_rows and not child.database.expires_rows:
            raise TypeError(
                f"{child.entity_type.__name__}.{reference.field} refers to "
                f"{parent.entity_type.__name__}, which expires in "
                f"{type(parent.database).__name__}: the reference would outlive it"
            )
        if reference.owned and child.entity_type.retention is None:
            raise TypeError(
                f"{child.entity_type.__name__}.{reference.field} is owned by "
                f"{parent.entity_type.__name__} in another database: give "
                f"{child.entity_type.__name__} a retention, so what a failed "
                "cleanup leaves expires"
            )


async def check_written_references(
    repository: "Repository[Any]", entity: Entity, changed_fields: list[str] | None
) -> None:
    """``ReferenceViolation`` unless each reference the database does not
    check names an entity that exists now; ``changed_fields`` ``None``: all
    of them, as in a create."""
    run_service = repository.run_service
    for reference in references_of(repository.entity_type):
        if reference.many or (
            changed_fields is not None and reference.field not in changed_fields
        ):
            continue
        target = run_service.repository_of(reference.target.entity_name)
        named = getattr(entity, reference.field)
        if target is None or named is None or database_enforces(repository, target):
            continue
        if await target.get(named) is None:
            raise ReferenceViolation(
                f"{repository.entity_name} {entity.id}: {reference.field} names "
                f"{target.entity_name} {named}, which does not exist"
            )
