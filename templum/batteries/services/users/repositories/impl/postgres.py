"""The tables are created by a migration of the product. That of users is
named after its model and has a column for each field the product adds::

CREATE TABLE users (
    id uuid PRIMARY KEY,
    email text NOT NULL UNIQUE,
    roles text[] NOT NULL,
    disabled boolean NOT NULL,
    created_at timestamptz NOT NULL
);
CREATE TABLE user_passwords (
    id uuid PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    password_hash text NOT NULL
);
CREATE TABLE user_tokens (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    name text,
    token_hash text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX ON user_tokens (user_id);

Passwords need no class: ``PostgresRepository(pool, UserPassword)``.
"""

from typing import Final
from uuid import UUID

from templum.batteries.integrations.repositories.impl.postgres import PostgresRepository
from templum.batteries.services.users.repositories.base import (
    BaseUserRepository,
    BaseUserTokenRepository,
)
from templum.batteries.services.users.schemas import User, UserToken


class PostgresUserRepository[T: User](PostgresRepository[T], BaseUserRepository[T]):
    """``PostgresUserRepository(pool, User)``; with queries of its own,
    ``class EmployeeRepository(PostgresUserRepository[Employee])``."""

    _SELECT_BY_EMAIL: Final = 'SELECT * FROM "{table}" WHERE email = $1'

    async def get_by_email(self, email: str) -> T | None:
        sql = self._SELECT_BY_EMAIL.format(table=self._table)
        found = await self._fetch(sql, email)
        return found[0] if found else None


class PostgresUserTokenRepository(
    PostgresRepository[UserToken], BaseUserTokenRepository
):
    _SELECT_BY_USER: Final = """
        SELECT * FROM user_tokens WHERE user_id = $1 ORDER BY created_at DESC
    """

    async def get_by_hash(self, token_hash: str) -> UserToken | None:
        found = await self._fetch(
            "SELECT * FROM user_tokens WHERE token_hash = $1", token_hash
        )
        return found[0] if found else None

    async def list_by_user(self, user_id: UUID) -> list[UserToken]:
        return await self._fetch(self._SELECT_BY_USER, user_id)

    async def delete_by_user(self, user_id: UUID) -> None:
        await self._execute("DELETE FROM user_tokens WHERE user_id = $1", user_id)
