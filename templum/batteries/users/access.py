from typing import Any

from templum.batteries.users.principal import UserPrincipal
from templum.runtime.entities.access import AccessPolicy, Principal
from templum.runtime.entities.entity import Entity
from templum.runtime.entities.errors import AccessDenied


class RoleAccessPolicy[TEntity: Entity](AccessPolicy[TEntity]):
    """Access by role: a caller may do an action when it has any of the roles
    given for that action. Reading is all or nothing."""

    def __init__(
        self,
        *,
        read_roles: set[str],
        create_roles: set[str],
        update_roles: set[str],
        delete_roles: set[str],
    ) -> None:
        self._read_roles = read_roles
        self._create_roles = create_roles
        self._update_roles = update_roles
        self._delete_roles = delete_roles

    def can_create(self, principal: Principal, entity: TEntity) -> bool:
        return _has_any_role(principal, self._create_roles)

    def can_update(
        self, principal: Principal, current: TEntity, updated: TEntity
    ) -> bool:
        return _has_any_role(principal, self._update_roles)

    def can_delete(self, principal: Principal, current: TEntity) -> bool:
        return _has_any_role(principal, self._delete_roles)

    def read_filter(self, principal: Principal) -> dict[str, Any] | None:
        if not _has_any_role(principal, self._read_roles):
            raise AccessDenied("reading is not allowed")
        return None


def _has_any_role(principal: Principal, roles: set[str]) -> bool:
    return isinstance(principal, UserPrincipal) and bool(principal.roles & roles)
