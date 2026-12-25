from abc import abstractmethod
from uuid import UUID

from templum.batteries.integrations.repositories.base import BaseRepository
from templum.batteries.services.users.schemas import User, UserToken


class BaseUserRepository[T: User](BaseRepository[T]):
    @abstractmethod
    async def get_by_email(self, email: str) -> T | None: ...


class BaseUserTokenRepository(BaseRepository[UserToken]):
    @abstractmethod
    async def get_by_hash(self, token_hash: str) -> UserToken | None: ...

    @abstractmethod
    async def list_by_user(self, user_id: UUID) -> list[UserToken]:
        """The newest first."""

    @abstractmethod
    async def delete_by_user(self, user_id: UUID) -> None: ...
