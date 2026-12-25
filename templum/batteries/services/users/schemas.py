from datetime import datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator

from templum.runtime.clock import utc_now


def normalize_email(email: str) -> str:
    return email.strip().lower()


class User(BaseModel):
    """What every product knows of a user. One with fields of its own inherits
    it, ``class Employee(User)``, and is stored in a table of that name."""

    id: UUID = Field(default_factory=uuid4)
    email: str
    roles: list[str] = Field(default_factory=list)
    disabled: bool = False
    created_at: datetime = Field(default_factory=utc_now)

    _normalize_email = field_validator("email")(normalize_email)


class UserPassword(BaseModel):
    """A user who signs in only in other ways has none."""

    id: UUID
    """The id of the user."""
    password_hash: str = Field(exclude=True, repr=False)


class UserToken(BaseModel):
    """A token a user is known by; only its hash is stored, and it is never
    shown."""

    id: UUID = Field(default_factory=uuid4)
    user_id: UUID
    name: str | None = None
    """What the user calls it, such as the program it is for."""
    token_hash: str = Field(exclude=True, repr=False)
    created_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime


class IssuedToken(BaseModel):
    token: str
    """Shown once."""
    stored: UserToken


class LoginRequest(BaseModel):
    email: str
    password: str


class LoginResponse(BaseModel):
    token: str
