from uuid import uuid4

from templum.batteries.webhooks.entities import WebhookDelivery, WebhookSubscription
from templum.batteries.webhooks.event import WebhookEvent
from templum.runtime.clock import utc_now
from templum.runtime.entities.service import EntityService
from templum.runtime.entities.write_hooks.base import BaseWriteHook, EntityWrite


class CreateWebhookDeliveries(BaseWriteHook):
    """On every write, a ``WebhookDelivery`` for every enabled subscription to
    it, in the write's transaction: a write that rolls back sends nothing,
    and a committed one is never lost. Writes without subscriptions cost one
    read."""

    def __init__(
        self,
        subscriptions: EntityService[WebhookSubscription],
        deliveries: EntityService[WebhookDelivery],
    ) -> None:
        self._subscriptions = subscriptions
        self._deliveries = deliveries
        self._own_entities = {subscriptions.entity_name, deliveries.entity_name}

    async def on_write(self, write: EntityWrite) -> None:
        if write.entity_name in self._own_entities:
            return
        subscriptions = await self._subscriptions.find(
            {"target_entity": write.entity_name, "enabled": True}
        )
        matching = [s for s in subscriptions if write.operation in s.operations]
        if not matching:
            return
        event = WebhookEvent(
            type=f"{write.entity_name}.{write.operation}",
            timestamp=utc_now(),
            changed_fields=write.changed_fields,
            data=write.entity_snapshot.model_dump(mode="json"),
        ).model_dump(mode="json")
        for subscription in matching:
            await self._deliveries.create(
                WebhookDelivery(
                    subscription_id=subscription.id,
                    message_id=f"msg_{uuid4().hex}",
                    event=event,
                ),
                write.author,
            )
