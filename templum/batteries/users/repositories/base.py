from abc import abstractmethod
from uuid import UUID

from templum.batteries.users.schemas import StoredUser, UserToken
from templum.runtime.repositories.base import BaseRepository


class BaseUserRepository(BaseRepository[StoredUser]):
    """``create`` raises ``EmailTaken`` when another user has the email."""

    @abstractmethod
    async def get_by_email(self, email: str) -> StoredUser | None: ...


class BaseUserTokenRepository(BaseRepository[UserToken]):
    @abstractmethod
    async def get_by_hash(self, token_hash: str) -> UserToken | None: ...

    @abstractmethod
    async def delete_by_user(self, user_id: UUID) -> None: ...
