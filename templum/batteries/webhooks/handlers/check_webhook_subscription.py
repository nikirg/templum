import ipaddress
from urllib.parse import urlsplit

from templum.batteries.webhooks.entities import WebhookSubscription
from templum.runtime.entities.errors import WriteRejected
from templum.runtime.handlers.context import RunContext
from templum.runtime.handlers.handler import TransactionalEntityHandler


class CheckWebhookSubscription(
    TransactionalEntityHandler[WebhookSubscription, None],
    on_created=True,
    on_updated=(WebhookSubscription.url, WebhookSubscription.target_entity),
):
    """Rejects a subscription to an entity outside ``entity_names`` and a url
    the api must not call: not https (unless ``allow_insecure_urls``, for
    local runs), or a loopback, private or link-local address. Host names are
    not resolved here, so a name pointing inside the network is the network's
    to block (an egress proxy)."""

    def __init__(
        self, entity_names: list[str], *, allow_insecure_urls: bool = False
    ) -> None:
        self.entity_names = set(entity_names)
        self.allow_insecure_urls = allow_insecure_urls

    async def run(
        self, entity_snapshot: WebhookSubscription, context: RunContext
    ) -> None:
        if entity_snapshot.target_entity not in self.entity_names:
            raise WriteRejected(
                f"{entity_snapshot.target_entity} has no webhooks; "
                f"available: {', '.join(sorted(self.entity_names))}"
            )
        if reason := self._refused_url(entity_snapshot.url):
            raise WriteRejected(f"the url {reason}")

    def _refused_url(self, url: str) -> str | None:
        parts = urlsplit(url)
        if parts.scheme not in ("https", "http") or not parts.hostname:
            return "must be an http(s) address"
        if self.allow_insecure_urls:
            return None
        if parts.scheme != "https":
            return "must be https"
        if parts.hostname == "localhost":
            return "must not point at the api's own machine"
        try:
            address = ipaddress.ip_address(parts.hostname)
        except ValueError:
            return None
        if address.is_loopback or address.is_private or address.is_link_local:
            return "must not point inside the network"
        return None
