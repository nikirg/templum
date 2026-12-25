from templum.batteries.services.users.exceptions import WrongCredentials
from templum.batteries.services.users.schemas import LoginRequest, LoginResponse
from templum.batteries.services.users.service import UserService
from templum.runtime.extras import needs_extra
from templum.runtime.http.dependencies import DependencyInjector

with needs_extra("web", "fastapi"):
    from fastapi import APIRouter, Depends, HTTPException, status

login_router = APIRouter(prefix="/auth", tags=["auth"])


@login_router.post("/login")
async def login(
    body: LoginRequest,
    users: UserService = Depends(DependencyInjector.provide(UserService)),
) -> LoginResponse:
    """A new bearer token for a right email and password."""
    try:
        user = await users.check_password(body.email, body.password)
    except WrongCredentials as error:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "wrong email or password"
        ) from error
    issued = await users.issue_token(user.id)
    return LoginResponse(token=issued.token)
