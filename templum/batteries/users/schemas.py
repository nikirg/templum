from datetime import datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from templum.runtime.clock import utc_now


class User(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    email: str
    roles: list[str] = Field(default_factory=list)
    disabled: bool = False
    created_at: datetime = Field(default_factory=utc_now)


class StoredUser(User):
    """A row of the table. Never leaves ``UserService``."""

    password_hash: str

    def without_password(self) -> User:
        return User.model_validate(self.model_dump(exclude={"password_hash"}))


class UserToken(BaseModel):
    """A bearer token of a user; only its hash is stored."""

    id: UUID = Field(default_factory=uuid4)
    user_id: UUID
    token_hash: str
    expires_at: datetime


class LoginRequest(BaseModel):
    email: str
    password: str


class LoginResponse(BaseModel):
    token: str
