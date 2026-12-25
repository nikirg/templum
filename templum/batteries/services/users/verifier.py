from templum.batteries.services.users.cookie import SessionCookie
from templum.batteries.services.users.exceptions import InvalidUserToken
from templum.batteries.services.users.schemas import User
from templum.batteries.services.users.service import UserService
from templum.runtime.extras import needs_extra
from templum.runtime.http.authentication.base import BaseTokenVerifier, bearer_token
from templum.runtime.http.authentication.errors import InvalidToken

with needs_extra("web", "fastapi"):
    from fastapi import Request


class UserTokenVerifier[T: User](BaseTokenVerifier[T]):
    """The user a token of ``UserService`` belongs to. Programs send it in the
    ``Authorization`` header; given a ``session_cookie``, browsers send it in
    the cookie."""

    def __init__(
        self, users: UserService[T], session_cookie: SessionCookie | None = None
    ) -> None:
        self._users = users
        self._session_cookie = session_cookie

    def read_token(self, request: Request) -> str | None:
        token = bearer_token(request)
        if token is None and self._session_cookie is not None:
            return self._session_cookie.read(request)
        return token

    async def verify(self, token: str) -> T:
        try:
            return await self._users.get_by_token(token)
        except InvalidUserToken as error:
            raise InvalidToken("unknown or expired token") from error
