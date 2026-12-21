from dataclasses import dataclass
from datetime import timedelta

from templum.batteries.webhooks.sending.base import BaseWebhookSender
from templum.batteries.webhooks.sending.errors import WebhookNotSent


@dataclass(frozen=True)
class SentWebhook:
    url: str
    headers: dict[str, str]
    body: bytes


class FakeWebhookSender(BaseWebhookSender):
    """Keeps the requests in ``sent`` and answers with the next of
    ``statuses`` (200 once they run out); a status of 0 is an unreachable
    receiver."""

    def __init__(self, statuses: list[int] | None = None) -> None:
        self.sent: list[SentWebhook] = []
        self._statuses = list(statuses or [])

    async def post(
        self, url: str, headers: dict[str, str], body: bytes, timeout: timedelta
    ) -> int:
        self.sent.append(SentWebhook(url, headers, body))
        status = self._statuses.pop(0) if self._statuses else 200
        if status == 0:
            raise WebhookNotSent(f"{url}: unreachable")
        return status
