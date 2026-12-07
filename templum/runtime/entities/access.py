from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, ConfigDict

from templum.runtime.entities.author import Author
from templum.runtime.entities.entity import Entity


class Principal(BaseModel):
    """The caller of the api, as the product's authentication sees it.

    The runtime knows only ``user_id``, which becomes the ``Author`` of the
    caller's writes; a product or a battery subclasses it to add what its
    policies need (roles, tenant).
    """

    model_config = ConfigDict(frozen=True)

    user_id: str

    def as_author(self) -> Author:
        return Author(user_id=self.user_id)


class AccessPolicy[TEntity: Entity](ABC):
    """Who may do what with one entity through the api.

    Routers ask the policy before calling a service: ``can_create``,
    ``can_update`` and ``can_delete`` before a write (a refusal is
    ``AccessDenied``, 403), ``read_filter`` to narrow a list, ``can_read`` for
    one entity (an entity the caller may not read is answered as missing).
    Handlers never ask it: they call services directly.
    """

    @abstractmethod
    def can_create(self, principal: Principal, entity: TEntity) -> bool: ...

    @abstractmethod
    def can_update(
        self, principal: Principal, current: TEntity, updated: TEntity
    ) -> bool: ...

    @abstractmethod
    def can_delete(self, principal: Principal, current: TEntity) -> bool: ...

    @abstractmethod
    def read_filter(self, principal: Principal) -> dict[str, Any] | None:
        """Field values every entity the caller reads must have (``None``: all
        entities). Raise ``AccessDenied`` to refuse reading at all."""

    def can_read(self, principal: Principal, entity: TEntity) -> bool:
        read_filter = self.read_filter(principal) or {}
        return all(
            getattr(entity, field) == value for field, value in read_filter.items()
        )
