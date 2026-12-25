"""Users with passwords, roles and tokens. The model of a user is ``User`` or
one of the product that inherits it.

The setup creates ``UserService`` over its repositories and registers it with
``UserTokenVerifier(user_service)`` as ``BaseTokenVerifier``; with a
``SessionCookie`` the verifier also knows browsers. The HTTP parts
need the ``web`` extra and are imported from their modules:
``templum.batteries.services.users.verifier``, ``templum.batteries.services.users.cookie`` and
``templum.batteries.services.users.router``;
the repositories for Postgres are in
``templum.batteries.services.users.repositories.impl.postgres``.
"""

from templum.batteries.services.users.exceptions import (
    EmailTaken,
    InvalidUserToken,
    UserNotFound,
    UserTokenNotFound,
    WrongCredentials,
)
from templum.batteries.services.users.repositories.base import (
    BaseUserRepository,
    BaseUserTokenRepository,
)
from templum.batteries.services.users.schemas import (
    IssuedToken,
    User,
    UserPassword,
    UserToken,
)
from templum.batteries.services.users.service import UserService

__all__ = [
    "BaseUserRepository",
    "BaseUserTokenRepository",
    "EmailTaken",
    "InvalidUserToken",
    "IssuedToken",
    "User",
    "UserNotFound",
    "UserPassword",
    "UserService",
    "UserToken",
    "UserTokenNotFound",
    "WrongCredentials",
]
