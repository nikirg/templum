from abc import ABC, abstractmethod

from fastapi import Request

from templum.runtime.entities.access import Principal


class BaseAuthenticator(ABC):
    """Turns a request into its caller."""

    @abstractmethod
    async def authenticate(self, request: Request) -> Principal:
        """Raise ``fastapi.HTTPException(401)`` when the request carries no
        valid credentials."""
