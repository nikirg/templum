from abc import ABC, abstractmethod
from datetime import timedelta


class BaseWebhookSender(ABC):
    @abstractmethod
    async def post(
        self, url: str, headers: dict[str, str], body: bytes, timeout: timedelta
    ) -> int:
        """POST the body and return the response status; raise
        ``WebhookNotSent`` when the receiver cannot be reached."""
