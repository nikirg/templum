"""The tables are created by a migration of the product::

CREATE TABLE users (
    id uuid PRIMARY KEY,
    email text NOT NULL UNIQUE,
    roles text[] NOT NULL,
    disabled boolean NOT NULL,
    created_at timestamptz NOT NULL,
    password_hash text NOT NULL
);
CREATE TABLE user_tokens (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    token_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX ON user_tokens (user_id);
"""

from uuid import UUID

import asyncpg

from templum.batteries.postgres.repository import PostgresRepository
from templum.batteries.users.exceptions import EmailTaken
from templum.batteries.users.repositories.base import (
    BaseUserRepository,
    BaseUserTokenRepository,
)
from templum.batteries.users.schemas import StoredUser, UserToken


class PostgresUserRepository(PostgresRepository[StoredUser], BaseUserRepository):
    table = "users"

    async def create(self, item: StoredUser) -> None:
        try:
            await super().create(item)
        except asyncpg.UniqueViolationError as error:
            raise EmailTaken(item.email) from error

    async def get_by_email(self, email: str) -> StoredUser | None:
        found = await self._fetch("SELECT * FROM users WHERE email = $1", email)
        return found[0] if found else None


class PostgresUserTokenRepository(
    PostgresRepository[UserToken], BaseUserTokenRepository
):
    table = "user_tokens"

    async def get_by_hash(self, token_hash: str) -> UserToken | None:
        found = await self._fetch(
            "SELECT * FROM user_tokens WHERE token_hash = $1", token_hash
        )
        return found[0] if found else None

    async def delete_by_user(self, user_id: UUID) -> None:
        await self._execute("DELETE FROM user_tokens WHERE user_id = $1", user_id)
