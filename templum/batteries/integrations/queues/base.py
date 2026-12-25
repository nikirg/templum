from abc import ABC, abstractmethod
from datetime import timedelta

from pydantic import BaseModel

from templum.batteries.integrations.queues.schemas import Message


class BaseQueue[T: BaseModel](ABC):
    """Messages of one type. A popped message is hidden for a while and comes
    again unless it is acknowledged. For how long, and where messages are kept,
    is up to the implementation."""

    @abstractmethod
    async def push(self, body: T, delay: timedelta = timedelta(0)) -> None:
        """The message can be popped after ``delay``."""

    @abstractmethod
    async def pop(self) -> Message[T] | None:
        """The next message, None when there is none."""

    @abstractmethod
    async def heartbeat(self, message: Message[T]) -> None:
        """Whoever popped the message is alive and still works on it: it stays
        hidden for as long again, counted from now."""

    @abstractmethod
    async def ack(self, message: Message[T]) -> None:
        """The message is processed and must not come again."""
