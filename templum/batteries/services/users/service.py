import asyncio
import secrets
from datetime import timedelta
from uuid import UUID

from templum.batteries.integrations.repositories.base import BaseRepository
from templum.batteries.integrations.repositories.exceptions import (
    ItemAlreadyExists,
    ItemNotFound,
)
from templum.batteries.services.users.exceptions import (
    EmailTaken,
    InvalidUserToken,
    UserNotFound,
    UserTokenNotFound,
    WrongCredentials,
)
from templum.batteries.services.users.passwords import (
    hash_password,
    hash_token,
    password_matches,
)
from templum.batteries.services.users.repositories.base import (
    BaseUserRepository,
    BaseUserTokenRepository,
)
from templum.batteries.services.users.schemas import (
    IssuedToken,
    User,
    UserPassword,
    UserToken,
    normalize_email,
)
from templum.runtime.clock import utc_now
from templum.runtime.service import BaseService


class UserService[T: User](BaseService):
    """Users, their passwords and the tokens they are known by. ``T`` is
    ``User`` or a model of the product that inherits it::

        user_service = UserService(
            user_repository, password_repository, token_repository
        )
    """

    def __init__(
        self,
        users: BaseUserRepository[T],
        passwords: BaseRepository[UserPassword],
        tokens: BaseUserTokenRepository,
        token_lifetime: timedelta = timedelta(days=30),
    ) -> None:
        self._users = users
        self._passwords = passwords
        self._tokens = tokens
        self._token_lifetime = token_lifetime

    async def create(self, user: T, password: str | None = None) -> T:
        """Raise ``EmailTaken`` when another user has the email. With Postgres
        call it in ``pool.transaction()``: the user and the password are then
        stored together, or not at all."""
        try:
            await self._users.create(user)
        except ItemAlreadyExists as error:
            raise EmailTaken(user.email) from error
        if password is not None:
            await self._store_password(user.id, password)
        return user

    async def get(self, user_id: UUID) -> T:
        user = await self._users.get(user_id)
        if user is None:
            raise UserNotFound(f"no user {user_id}")
        return user

    async def get_page(self, limit: int = 100, offset: int = 0) -> list[T]:
        return await self._users.get_page(limit, offset)

    async def update(self, user: T) -> T:
        """Any fields: roles, ``disabled``, those of the product. A disabled
        user is out at once."""
        try:
            await self._users.update(user)
        except ItemNotFound as error:
            raise UserNotFound(f"no user {user.id}") from error
        except ItemAlreadyExists as error:
            raise EmailTaken(user.email) from error
        return user

    async def set_password(self, user_id: UUID, password: str | None) -> None:
        """Also ends every token of the user. ``None``, they have no password
        any more."""
        await self.get(user_id)
        if password is None:
            await self._passwords.delete(user_id)
        else:
            await self._store_password(user_id, password)
        await self._tokens.delete_by_user(user_id)

    async def has_password(self, user_id: UUID) -> bool:
        return await self._passwords.get(user_id) is not None

    async def check_password(self, email: str, password: str) -> T:
        """The user; raise ``WrongCredentials`` when there is none, the
        password is wrong or the user is disabled."""
        user = await self._users.get_by_email(normalize_email(email))
        stored = None if user is None else await self._passwords.get(user.id)
        if user is None or stored is None:
            # As long as for a wrong password, not to tell which emails exist.
            await asyncio.to_thread(hash_password, password)
            raise WrongCredentials
        matches = await asyncio.to_thread(
            password_matches, password, stored.password_hash
        )
        if not matches or user.disabled:
            raise WrongCredentials
        return user

    async def issue_token(
        self,
        user_id: UUID,
        lifetime: timedelta | None = None,
        name: str | None = None,
    ) -> IssuedToken:
        """Asks nothing: whoever calls it has made sure who the user is."""
        token = secrets.token_urlsafe(32)
        stored = UserToken(
            user_id=user_id,
            name=name,
            token_hash=hash_token(token),
            expires_at=utc_now()
            + (self._token_lifetime if lifetime is None else lifetime),
        )
        await self._tokens.create(stored)
        return IssuedToken(token=token, stored=stored)

    async def get_by_token(self, token: str) -> T:
        """Raise ``InvalidUserToken`` when the token lets nobody in."""
        stored = await self._tokens.get_by_hash(hash_token(token))
        if stored is None or stored.expires_at <= utc_now():
            raise InvalidUserToken
        user = await self._users.get(stored.user_id)
        if user is None or user.disabled:
            raise InvalidUserToken
        return user

    async def logout(self, token: str) -> None:
        stored = await self._tokens.get_by_hash(hash_token(token))
        if stored is not None:
            await self._tokens.delete(stored.id)

    async def list_tokens(self, user_id: UUID) -> list[UserToken]:
        """The newest first, expired ones too."""
        return await self._tokens.list_by_user(user_id)

    async def get_token(self, token_id: UUID) -> UserToken:
        token = await self._tokens.get(token_id)
        if token is None:
            raise UserTokenNotFound(f"no token {token_id}")
        return token

    async def revoke_token(self, token_id: UUID) -> None:
        await self._tokens.delete(token_id)

    async def _store_password(self, user_id: UUID, password: str) -> None:
        password_hash = await asyncio.to_thread(hash_password, password)
        stored = UserPassword(id=user_id, password_hash=password_hash)
        try:
            await self._passwords.update(stored)
        except ItemNotFound:
            await self._passwords.create(stored)
