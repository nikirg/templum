from abc import ABC, abstractmethod

from templum.batteries.integrations.email.schemas import EmailMessage
from templum.runtime.service import BaseService


class BaseEmailSender(BaseService, ABC):
    @abstractmethod
    async def send(self, message: EmailMessage) -> None:
        """Hand the letter to the mail server; raise ``EmailNotSent`` when it
        refuses it or cannot be reached."""
