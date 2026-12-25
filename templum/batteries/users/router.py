from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from templum.batteries.users.exceptions import WrongCredentials
from templum.batteries.users.schemas import LoginRequest, LoginResponse
from templum.batteries.users.service import UserService
from templum.runtime.http.dependencies import DependencyInjector

Users = Annotated[UserService, Depends(DependencyInjector.provide(UserService))]

login_router = APIRouter(prefix="/auth", tags=["auth"])


@login_router.post("/login")
async def login(body: LoginRequest, users: Users) -> LoginResponse:
    """A new bearer token for a right email and password."""
    try:
        return LoginResponse(token=await users.login(body.email, body.password))
    except WrongCredentials as error:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "wrong email or password"
        ) from error
