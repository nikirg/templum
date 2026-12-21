from datetime import datetime
from uuid import UUID

from pydantic import Field

from templum.runtime.entities.entity import SystemEntity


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
