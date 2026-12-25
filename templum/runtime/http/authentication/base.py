from abc import ABC, abstractmethod

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from templum.runtime.http.authentication.errors import InvalidToken
from templum.runtime.http.dependencies import DependencyInjector
from templum.runtime.service import BaseService

# Describes the token in OpenAPI; a missing one is refused below.
bearer_scheme = HTTPBearer(auto_error=False)


def bearer_token(request: Request) -> str | None:
    """The token of the ``Authorization`` header."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token.strip() or None if scheme.lower() == "bearer" else None


class BaseTokenVerifier[T: BaseModel](BaseService, ABC):
    """Turns a token into what it says about its owner: ``T``, a model of the
    product. An implementation writes only ``verify``.

    The setup registers it ``as_type=BaseTokenVerifier``, and routes take::

        user: TokenClaims = Depends(BaseTokenVerifier.authenticate)
    """

    @abstractmethod
    async def verify(self, token: str) -> T:
        """Raise ``InvalidToken`` when the token is not valid."""

    def read_token(self, request: Request) -> str | None:
        """Where the token is in a request; override it for one that comes
        elsewhere, such as in a cookie."""
        return bearer_token(request)

    # A classmethod, because Depends is written at import, before any verifier
    # exists: the instance is found by the class during the request.
    @classmethod
    async def authenticate(
        cls,
        request: Request,
        _: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    ) -> T:
        """For ``Depends``: what the token of the request says; 401
        without a valid one."""
        verifier = DependencyInjector.provide(cls)(request)
        refused = HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
        token = verifier.read_token(request)
        if token is None:
            raise refused
        try:
            return await verifier.verify(token)
        except InvalidToken as error:
            raise refused from error
