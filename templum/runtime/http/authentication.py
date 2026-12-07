import secrets
from abc import ABC, abstractmethod

from fastapi import HTTPException, Request, status
from pydantic import SecretStr

from templum.runtime.entities.access import Principal


class Authenticator(ABC):
    """Turns a request into its caller."""

    @abstractmethod
    async def authenticate(self, request: Request) -> Principal:
        """Raise ``fastapi.HTTPException(401)`` when the request carries no
        valid credentials."""


class StaticTokenAuthenticator(Authenticator):
    """One bearer token for the whole api; without a token every request is
    let in as the local user."""

    def __init__(self, token: SecretStr | None) -> None:
        self._token = token

    async def authenticate(self, request: Request) -> Principal:
        if self._token is None:
            return Principal(user_id="local")
        scheme, _, given = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(
            given, self._token.get_secret_value()
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unauthorized",
                headers={"WWW-Authenticate": 'Bearer realm="api"'},
            )
        return Principal(user_id="api")
