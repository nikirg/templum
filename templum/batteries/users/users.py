import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import Field

from templum.runtime.clock import utc_now
from templum.runtime.entities.access import AccessPolicy, Principal
from templum.runtime.entities.author import Author
from templum.runtime.entities.entity import Entity, SystemEntity
from templum.runtime.entities.errors import AccessDenied
from templum.runtime.entities.repository import Repository

_SCRYPT_COST = 2**14
_SCRYPT_BLOCK_SIZE = 8
_SCRYPT_PARALLELISM = 1


class User(SystemEntity):
    """A person who signs in to the api. Never expose it through the generic
    entity api: it holds the password hash."""

    email: str
    password_hash: str
    roles: list[str] = Field(default_factory=list)
    disabled: bool = False


class ApiToken(SystemEntity):
    """A bearer token of a user; only its hash is stored."""

    user_id: UUID
    token_hash: str
    expires_at: datetime | None = None


class UserPrincipal(Principal):
    """The caller signed in as a ``User``, with the user's roles."""

    roles: frozenset[str]


class EmailTaken(Exception):
    """A user with this email already exists."""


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
                token_hash=_hash_token(token),
                expires_at=utc_now() + expires_in if expires_in is not None else None,
            ),
            author,
        )
        return token

    async def revoke_token(self, token: str, author: Author) -> None:
        for stored in await self._tokens.find({"token_hash": _hash_token(token)}):
            await self._tokens.delete(stored.id, author)

    async def principal_for_token(self, token: str) -> UserPrincipal | None:
        """The caller a token belongs to, or ``None`` for an unknown, expired
        or disabled one."""
        found = await self._tokens.find({"token_hash": _hash_token(token)}, limit=1)
        if not found:
            return None
        stored = found[0]
        if stored.expires_at is not None and stored.expires_at <= utc_now():
            return None
        user = await self._users.get(stored.user_id)
        if user is None or user.disabled:
            return None
        return UserPrincipal(user_id=str(user.id), roles=frozenset(user.roles))


class RoleAccessPolicy[TEntity: Entity](AccessPolicy[TEntity]):
    """Access by role: a caller may do an action when it has any of the roles
    given for that action. Reading is all or nothing."""

    def __init__(
        self,
        *,
        read_roles: set[str],
        create_roles: set[str],
        update_roles: set[str],
        delete_roles: set[str],
    ) -> None:
        self._read_roles = read_roles
        self._create_roles = create_roles
        self._update_roles = update_roles
        self._delete_roles = delete_roles

    def can_create(self, principal: Principal, entity: TEntity) -> bool:
        return _has_any_role(principal, self._create_roles)

    def can_update(
        self, principal: Principal, current: TEntity, updated: TEntity
    ) -> bool:
        return _has_any_role(principal, self._update_roles)

    def can_delete(self, principal: Principal, current: TEntity) -> bool:
        return _has_any_role(principal, self._delete_roles)

    def read_filter(self, principal: Principal) -> dict[str, Any] | None:
        if not _has_any_role(principal, self._read_roles):
            raise AccessDenied("reading is not allowed")
        return None


def _has_any_role(principal: Principal, roles: set[str]) -> bool:
    return isinstance(principal, UserPrincipal) and bool(principal.roles & roles)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode(),
        salt=salt,
        n=_SCRYPT_COST,
        r=_SCRYPT_BLOCK_SIZE,
        p=_SCRYPT_PARALLELISM,
    )
    return f"scrypt${salt.hex()}${digest.hex()}"


def password_matches(password: str, password_hash: str) -> bool:
    _, salt, expected = password_hash.split("$")
    digest = hashlib.scrypt(
        password.encode(),
        salt=bytes.fromhex(salt),
        n=_SCRYPT_COST,
        r=_SCRYPT_BLOCK_SIZE,
        p=_SCRYPT_PARALLELISM,
    )
    return hmac.compare_digest(digest.hex(), expected)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
