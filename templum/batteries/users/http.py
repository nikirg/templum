"""Signing in over HTTP: bearer-token authentication and a login route.

Needs the ``web`` extra (``templum[web]``).
"""

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from templum.batteries.users.users import UserPrincipal, UserService
from templum.runtime.entities.author import Author
from templum.runtime.http.authentication import Authenticator


class BearerTokenAuthenticator(Authenticator):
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


class LoginRequest(BaseModel):
    email: str
    password: str


class LoginResponse(BaseModel):
    token: str


def login_router(user_service: UserService) -> APIRouter:
    """``POST /auth/login``: a new bearer token for a right email and
    password. Ready-made, like the runs router."""
    router = APIRouter(prefix="/auth", tags=["auth"])

    @router.post("/login")
    async def login(body: LoginRequest) -> LoginResponse:
        user = await user_service.verify_password(body.email, body.password)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="wrong email or password",
            )
        token = await user_service.issue_token(user, Author(user_id=str(user.id)))
        return LoginResponse(token=token)

    return router
