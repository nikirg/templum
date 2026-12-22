"""What goes with deleted entities besides their rows: the entities they own
in the same database, deleted by the database (their handler states are
deleted here), and those in other databases, deleted after the commit."""

import asyncio
import logging
from collections.abc import Coroutine
from typing import TYPE_CHECKING, Any

from templum.runtime.entities.reference_checks import database_enforces
from templum.runtime.entities.references import Reference, references_of
from templum.runtime.storage.base import AnyOf, BaseTransaction

if TYPE_CHECKING:
    from templum.runtime.entities.repository import Repository

logger = logging.getLogger("templum.entities")

type Deleted = list[tuple["Repository[Any]", list[Any]]]
"""Ids of deleted entities, by the repository of their entity."""


async def deleted_with(repository: "Repository[Any]", owner_ids: list[Any]) -> Deleted:
    """The entities the database deletes with ``owner_ids``: owned by them,
    and what those own in turn; read in the transaction, before the delete."""
    deleted: Deleted = []
    if not owner_ids:
        return deleted
    for child, reference in _owned_by(repository):
        if not database_enforces(child, repository):
            continue
        rows = await child.database.find(
            child.entity_name, {reference.field: AnyOf(owner_ids)}
        )
        if ids := [row["id"] for row in rows]:
            deleted.append((child, ids))
            deleted += await deleted_with(child, ids)
    return deleted


async def forget(deleted: Deleted) -> None:
    """Delete the handler states of deleted entities."""
    for repository, ids in deleted:
        await repository.run_service.forget_entities(repository.entity_name, ids)


async def delete_owned_elsewhere(deleted: Deleted) -> None:
    """Delete, quietly, what the deleted entities own in other databases; a
    failure is logged, and what is left expires by its retention."""
    for owner, ids in deleted:
        for child, reference in _owned_elsewhere(owner):
            try:
                await child.delete_quietly({reference.field: AnyOf(ids)})
            except Exception:
                logger.exception(
                    "deleting %s owned by deleted %s failed; they expire",
                    child.entity_name,
                    owner.entity_name,
                )


def delete_owned_elsewhere_after_commit(
    transaction: BaseTransaction, deleted: Deleted
) -> None:
    """``delete_owned_elsewhere`` in the background once ``transaction``
    commits."""
    if any(_owned_elsewhere(owner) for owner, _ in deleted):
        transaction.after_commit(
            lambda: _in_background(delete_owned_elsewhere(deleted))
        )


def _owned_by(
    repository: "Repository[Any]",
) -> list[tuple["Repository[Any]", Reference]]:
    return [
        (child, reference)
        for child in repository.run_service.repositories
        for reference in references_of(child.entity_type)
        if reference.owned and reference.target.entity_name == repository.entity_name
    ]


def _owned_elsewhere(
    repository: "Repository[Any]",
) -> list[tuple["Repository[Any]", Reference]]:
    return [
        (child, reference)
        for child, reference in _owned_by(repository)
        if not database_enforces(child, repository)
    ]


_background: set[asyncio.Task[None]] = set()


def _in_background(work: Coroutine[Any, Any, None]) -> None:
    task = asyncio.get_running_loop().create_task(work)
    _background.add(task)
    task.add_done_callback(_background.discard)
