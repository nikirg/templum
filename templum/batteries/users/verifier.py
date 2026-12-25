from templum.batteries.users.exceptions import InvalidUserToken
from templum.batteries.users.schemas import User
from templum.batteries.users.service import UserService
from templum.runtime.http.authentication.base import BaseTokenVerifier
from templum.runtime.http.authentication.errors import InvalidToken


class UserTokenVerifier(BaseTokenVerifier[User]):
    """The user a token of ``UserService.login`` belongs to."""

    def __init__(self, users: UserService) -> None:
        self._users = users

    async def verify(self, token: str) -> User:
        try:
            return await self._users.get_by_token(token)
        except InvalidUserToken as error:
            raise InvalidToken("unknown or expired token") from error
