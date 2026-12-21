"""Users with passwords, roles and bearer tokens, and role-based access.

The HTTP part needs the ``web`` extra and is imported from its modules:
``BearerTokenAuthenticator`` from ``templum.batteries.users.authentication``,
``login_router`` from ``templum.batteries.users.router``.
"""

from templum.batteries.users.access import RoleAccessPolicy
from templum.batteries.users.entities import ApiToken, User
from templum.batteries.users.errors import EmailTaken
from templum.batteries.users.principal import UserPrincipal
from templum.batteries.users.service import UserService

__all__ = [
    "ApiToken",
    "EmailTaken",
    "RoleAccessPolicy",
    "User",
    "UserPrincipal",
    "UserService",
]
