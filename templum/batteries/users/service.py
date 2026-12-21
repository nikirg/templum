import secrets
from datetime import timedelta

from templum.batteries.users.entities import ApiToken, User
from templum.batteries.users.errors import EmailTaken
from templum.batteries.users.passwords import (
    hash_password,
    hash_token,
    password_matches,
)
from templum.batteries.users.principal import UserPrincipal
from templum.runtime.clock import utc_now
from templum.runtime.entities.author import Author
from templum.runtime.entities.repository import Repository


class UserService:
    """Creating users, checking passwords and issuing bearer tokens."""

    def __init__(self, users: Repository[User], tokens: Repository[ApiToken]) -> None:
        self._users = users
        self._tokens = tokens

    async def create_user(
        self, email: str, password: str, roles: list[str], author: Author
    ) -> User:
        email = email.strip().lower()
        async with self._users.transaction():
            if await self._users.find({"email": email}, limit=1):
                raise EmailTaken(email)
            user = User(email=email, password_hash=hash_password(password), roles=roles)
            return (await self._users.create(user, author)).item

    async def verify_password(self, email: str, password: str) -> User | None:
        """The user when the password is right and the user is not disabled."""
        found = await self._users.find({"email": email.strip().lower()}, limit=1)
        if not found or found[0].disabled:
            return None
        return found[0] if password_matches(password, found[0].password_hash) else None

    async def issue_token(
        self, user: User, author: Author, expires_in: timedelta | None = None
    ) -> str:
        token = secrets.token_urlsafe(32)
        await self._tokens.create(
            ApiToken(
                user_id=user.id,
                token_hash=hash_token(token),
                expires_at=utc_now() + expires_in if expires_in is not None else None,
            ),
            author,
        )
        return token

    async def revoke_token(self, token: str, author: Author) -> None:
        for stored in await self._tokens.find({"token_hash": hash_token(token)}):
            await self._tokens.delete(stored.id, author)

    async def principal_for_token(self, token: str) -> UserPrincipal | None:
        """The caller a token belongs to, or ``None`` for an unknown, expired
        or disabled one."""
        found = await self._tokens.find({"token_hash": hash_token(token)}, limit=1)
        if not found:
            return None
        stored = found[0]
        if stored.expires_at is not None and stored.expires_at <= utc_now():
            return None
        user = await self._users.get(stored.user_id)
        if user is None or user.disabled:
            return None
        return UserPrincipal(user_id=str(user.id), roles=frozenset(user.roles))
