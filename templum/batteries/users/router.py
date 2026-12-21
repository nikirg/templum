from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from templum.batteries.users.schemas import LoginRequest, LoginResponse
from templum.batteries.users.service import UserService
from templum.runtime.entities.author import Author
from templum.runtime.http.dependencies import DependencyInjector

Users = Annotated[UserService, Depends(DependencyInjector.provide(UserService))]

login_router = APIRouter(prefix="/auth", tags=["auth"])
"""``POST /auth/login``. Ready-made, like the runs router; the setup lists
``UserService`` in ``INJECTABLE``."""


@login_router.post("/login")
async def login(body: LoginRequest, users: Users) -> LoginResponse:
    """A new bearer token for a right email and password."""
    user = await users.verify_password(body.email, body.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="wrong email or password",
        )
    token = await users.issue_token(user, Author(user_id=str(user.id)))
    return LoginResponse(token=token)
