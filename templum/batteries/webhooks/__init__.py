"""Webhooks: outside systems subscribe to writes of entities and get a signed
POST on each. Needs the ``webhooks`` and ``web`` extras
(``templum[webhooks,web]``).

Every write creates a ``WebhookDelivery`` per matching subscription in its own
transaction (a write hook), and ``DeliverWebhook`` sends it, trying again
with pauses. The setup wires it::

    subscriptions = EntityService(Repository(WebhookSubscription, database, runs))
    deliveries = EntityService(Repository(WebhookDelivery, database, runs))
    subscriptions.register_handlers(
        transactional_handler=CheckWebhookSubscription(["claim", "payer"])
    )
    deliveries.register_handlers(
        background_handler=DeliverWebhook(deliveries, subscriptions, sender)
    )
    runs.register_write_hooks([CreateWebhookDeliveries(subscriptions, deliveries)])

with ``sender = HttpWebhookSender()`` (closed in ``dispose``), a subclass of
``WebhookAccessPolicy`` that says who may subscribe, and ``webhook_router``
(from ``templum.batteries.webhooks.router``) in the routers.
"""

from templum.batteries.webhooks.access import WebhookAccessPolicy
from templum.batteries.webhooks.entities import (
    WebhookDelivery,
    WebhookDeliveryStatus,
    WebhookSubscription,
)
from templum.batteries.webhooks.event import WebhookEvent
from templum.batteries.webhooks.handlers.check_webhook_subscription import (
    CheckWebhookSubscription,
)
from templum.batteries.webhooks.handlers.deliver_webhook import (
    DeliverWebhook,
    WebhookNotDelivered,
)
from templum.batteries.webhooks.sending.base import BaseWebhookSender
from templum.batteries.webhooks.sending.errors import WebhookNotSent
from templum.batteries.webhooks.sending.fake import FakeWebhookSender, SentWebhook
from templum.batteries.webhooks.sending.http import HttpWebhookSender
from templum.batteries.webhooks.write_hook import CreateWebhookDeliveries

__all__ = [
    "BaseWebhookSender",
    "CheckWebhookSubscription",
    "CreateWebhookDeliveries",
    "DeliverWebhook",
    "FakeWebhookSender",
    "HttpWebhookSender",
    "SentWebhook",
    "WebhookAccessPolicy",
    "WebhookDelivery",
    "WebhookDeliveryStatus",
    "WebhookEvent",
    "WebhookNotDelivered",
    "WebhookNotSent",
    "WebhookSubscription",
]
