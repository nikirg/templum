from abc import ABC, abstractmethod
from uuid import UUID

from pydantic import BaseModel


class Message[T: BaseModel](BaseModel):
    id: UUID
    body: T


class BaseQueue[T: BaseModel](ABC):
    """Messages of one type. How long a popped message stays hidden, how often
    it is retried and where it is kept is up to the implementation."""

    @abstractmethod
    async def push(self, body: T) -> None: ...

    @abstractmethod
    async def pop(self) -> Message[T] | None:
        """The next message, None when there is none."""

    @abstractmethod
    async def ack(self, message: Message[T]) -> None:
        """The message is processed and must not come again."""
