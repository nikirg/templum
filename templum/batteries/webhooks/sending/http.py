from datetime import timedelta

import niquests

from templum.batteries.webhooks.sending.base import BaseWebhookSender
from templum.batteries.webhooks.sending.errors import WebhookNotSent


class HttpWebhookSender(BaseWebhookSender):
    """Sends over HTTP; redirects are not followed. Closed in the setup's
    ``dispose``."""

    def __init__(self) -> None:
        self._session = niquests.AsyncSession()

    async def close(self) -> None:
        await self._session.close()

    async def post(
        self, url: str, headers: dict[str, str], body: bytes, timeout: timedelta
    ) -> int:
        try:
            response = await self._session.post(
                url,
                headers=headers,
                data=body,
                timeout=timeout.total_seconds(),
                allow_redirects=False,
            )
        except niquests.RequestException as error:
            raise WebhookNotSent(f"{url}: {error}") from error
        if response.status_code is None:
            raise WebhookNotSent(f"{url}: no response status")
        return response.status_code
