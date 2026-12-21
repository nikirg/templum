from fastapi import HTTPException, Request, status

from templum.batteries.users.principal import UserPrincipal
from templum.batteries.users.service import UserService
from templum.runtime.http.authentication.base import BaseAuthenticator


class BearerTokenAuthenticator(BaseAuthenticator):
    """The caller of the bearer token in the ``Authorization`` header."""

    def __init__(self, user_service: UserService) -> None:
        self._user_service = user_service

    async def authenticate(self, request: Request) -> UserPrincipal:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        principal = (
            await self._user_service.principal_for_token(token)
            if scheme.lower() == "bearer" and token
            else None
        )
        if principal is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                headers={"WWW-Authenticate": "Bearer"},
            )
        return principal
