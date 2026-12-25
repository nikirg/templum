from abc import ABC, abstractmethod
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from templum.runtime.dependencies.base import BaseDependency
from templum.runtime.http.authentication.errors import InvalidToken
from templum.runtime.http.dependencies import DependencyInjector


class BaseTokenVerifier[T: BaseModel](BaseDependency, ABC):
    """Turns a token into what it says about its owner: ``T``, a model of the
    product. An implementation writes only ``verify``.

    The setup registers it ``as_type=BaseTokenVerifier``, and routes take::

        CurrentUser = Annotated[TokenClaims, Depends(BaseTokenVerifier.authenticate)]
    """

    @abstractmethod
    async def verify(self, token: str) -> T:
        """Raise ``InvalidToken`` when the token is not valid."""

    # A classmethod, because Depends is written at import, before any verifier
    # exists: the instance is found by the class during the request.
    @classmethod
    async def authenticate(
        cls,
        request: Request,
        bearer: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())],
    ) -> T:
        """For ``Depends``: what the bearer token of the request says; 401
        without a valid one."""
        verifier = DependencyInjector.provide(cls)(request)
        try:
            return await verifier.verify(bearer.credentials)
        except InvalidToken as error:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Not authenticated",
                headers={"WWW-Authenticate": "Bearer"},
            ) from error
