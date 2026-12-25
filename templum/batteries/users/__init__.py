"""Users with passwords, roles and bearer tokens.

The setup creates ``UserService`` over its repositories and registers it with
``UserTokenVerifier(user_service)`` as ``BaseTokenVerifier``. The HTTP parts
need the ``web`` extra and are imported from their modules:
``templum.batteries.users.verifier`` and ``templum.batteries.users.router``;
the repositories for Postgres are in
``templum.batteries.users.repositories.postgres``.
"""

from templum.batteries.users.exceptions import (
    EmailTaken,
    InvalidUserToken,
    UserNotFound,
    WrongCredentials,
)
from templum.batteries.users.repositories.base import (
    BaseUserRepository,
    BaseUserTokenRepository,
)
from templum.batteries.users.schemas import StoredUser, User, UserToken
from templum.batteries.users.service import UserService

__all__ = [
    "BaseUserRepository",
    "BaseUserTokenRepository",
    "EmailTaken",
    "InvalidUserToken",
    "StoredUser",
    "User",
    "UserNotFound",
    "UserService",
    "UserToken",
    "WrongCredentials",
]
