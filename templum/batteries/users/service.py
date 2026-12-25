import asyncio
import secrets
from datetime import timedelta
from uuid import UUID

from templum.batteries.users.exceptions import (
    InvalidUserToken,
    UserNotFound,
    WrongCredentials,
)
from templum.batteries.users.passwords import (
    hash_password,
    hash_token,
    password_matches,
)
from templum.batteries.users.repositories.base import (
    BaseUserRepository,
    BaseUserTokenRepository,
)
from templum.batteries.users.schemas import StoredUser, User, UserToken
from templum.runtime.clock import utc_now
from templum.runtime.dependencies.base import BaseDependency


class UserService(BaseDependency):
    """Users, their passwords and the bearer tokens they sign in with."""

    def __init__(
        self,
        users: BaseUserRepository,
        tokens: BaseUserTokenRepository,
        token_lifetime: timedelta = timedelta(days=30),
    ) -> None:
        self._users = users
        self._tokens = tokens
        self._token_lifetime = token_lifetime

    async def create(
        self, email: str, password: str, roles: list[str] | None = None
    ) -> User:
        """Raise ``EmailTaken`` when another user has the email."""
        user = StoredUser(
            email=_normalized(email),
            roles=roles or [],
            password_hash=await asyncio.to_thread(hash_password, password),
        )
        await self._users.create(user)
        return user.without_password()

    async def get(self, user_id: UUID) -> User:
        return (await self._get_stored(user_id)).without_password()

    async def set_roles(self, user_id: UUID, roles: list[str]) -> None:
        user = await self._get_stored(user_id)
        await self._users.update(user.model_copy(update={"roles": roles}))

    async def set_password(self, user_id: UUID, password: str) -> None:
        """Also signs the user out everywhere."""
        user = await self._get_stored(user_id)
        password_hash = await asyncio.to_thread(hash_password, password)
        await self._users.update(
            user.model_copy(update={"password_hash": password_hash})
        )
        await self._tokens.delete_by_user(user_id)

    async def disable(self, user_id: UUID) -> None:
        user = await self._get_stored(user_id)
        await self._users.update(user.model_copy(update={"disabled": True}))

    async def enable(self, user_id: UUID) -> None:
        user = await self._get_stored(user_id)
        await self._users.update(user.model_copy(update={"disabled": False}))

    async def login(self, email: str, password: str) -> str:
        """A new token; raise ``WrongCredentials`` when there is no such user,
        the password is wrong or the user is disabled."""
        user = await self._users.get_by_email(_normalized(email))
        if user is None:
            # As long as for a wrong password, not to tell which emails exist.
            await asyncio.to_thread(hash_password, password)
            raise WrongCredentials
        matches = await asyncio.to_thread(
            password_matches, password, user.password_hash
        )
        if not matches or user.disabled:
            raise WrongCredentials
        token = secrets.token_urlsafe(32)
        await self._tokens.create(
            UserToken(
                user_id=user.id,
                token_hash=hash_token(token),
                expires_at=utc_now() + self._token_lifetime,
            )
        )
        return token

    async def logout(self, token: str) -> None:
        stored = await self._tokens.get_by_hash(hash_token(token))
        if stored is not None:
            await self._tokens.delete(stored.id)

    async def get_by_token(self, token: str) -> User:
        """Raise ``InvalidUserToken`` when the token lets nobody in."""
        stored = await self._tokens.get_by_hash(hash_token(token))
        if stored is None or stored.expires_at <= utc_now():
            raise InvalidUserToken
        user = await self._users.get(stored.user_id)
        if user is None or user.disabled:
            raise InvalidUserToken
        return user.without_password()

    async def _get_stored(self, user_id: UUID) -> StoredUser:
        user = await self._users.get(user_id)
        if user is None:
            raise UserNotFound(f"no user {user_id}")
        return user


def _normalized(email: str) -> str:
    return email.strip().lower()
