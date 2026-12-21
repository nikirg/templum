import json
from collections.abc import Sequence
from datetime import timedelta

from templum.batteries.webhooks.entities import (
    WebhookDelivery,
    WebhookDeliveryStatus,
    WebhookSubscription,
)
from templum.batteries.webhooks.sending.base import BaseWebhookSender
from templum.batteries.webhooks.sending.errors import WebhookNotSent
from templum.batteries.webhooks.signature import signed_headers
from templum.runtime.clock import utc_now
from templum.runtime.entities.service import EntityService
from templum.runtime.handlers.context import RunContext
from templum.runtime.handlers.handler import EntityHandler

DEFAULT_RETRY_DELAYS = (
    timedelta(seconds=10),
    timedelta(minutes=1),
    timedelta(minutes=10),
    timedelta(hours=1),
    timedelta(hours=6),
)


class WebhookNotDelivered(Exception):
    """Every attempt failed: the delivery and its run are failed."""


class DeliverWebhook(EntityHandler[WebhookDelivery, None], on_created=True):
    """POSTs the event of a new delivery, signed with the subscription's
    secret. A 2xx answer delivers it; anything else is tried again after each
    of ``retry_delays`` (sleeping frees the replica), then the delivery fails.
    A subscription deleted or disabled meanwhile cancels the delivery."""

    def __init__(
        self,
        deliveries: EntityService[WebhookDelivery],
        subscriptions: EntityService[WebhookSubscription],
        sender: BaseWebhookSender,
        *,
        retry_delays: Sequence[timedelta] = DEFAULT_RETRY_DELAYS,
        timeout: timedelta = timedelta(seconds=10),
    ) -> None:
        self.deliveries = deliveries
        self.subscriptions = subscriptions
        self.sender = sender
        self.retry_delays = list(retry_delays)
        self.timeout = timeout

    async def run(self, entity_snapshot: WebhookDelivery, context: RunContext) -> None:
        body = json.dumps(entity_snapshot.event, separators=(",", ":")).encode()
        for delay in [*self.retry_delays, None]:
            context.raise_if_cancel_requested()
            delivery = await self.deliveries.get_existing(entity_snapshot.id)
            subscription = await self.subscriptions.get(delivery.subscription_id)
            if subscription is None or not subscription.enabled:
                await self._save(
                    delivery,
                    context,
                    status=WebhookDeliveryStatus.CANCELLED,
                    error="the subscription is deleted or disabled",
                )
                return
            response_status, error = await self._attempt(subscription, delivery, body)
            if error is None:
                await self._save(
                    delivery,
                    context,
                    status=WebhookDeliveryStatus.DELIVERED,
                    attempts=delivery.attempts + 1,
                    response_status=response_status,
                    error=None,
                    delivered_at=utc_now(),
                )
                return
            await self._save(
                delivery,
                context,
                status=(
                    WebhookDeliveryStatus.PENDING
                    if delay is not None
                    else WebhookDeliveryStatus.FAILED
                ),
                attempts=delivery.attempts + 1,
                response_status=response_status,
                error=error,
            )
            if delay is None:
                raise WebhookNotDelivered(error)
            await context.sleep_until(utc_now() + delay)

    async def _attempt(
        self,
        subscription: WebhookSubscription,
        delivery: WebhookDelivery,
        body: bytes,
    ) -> tuple[int | None, str | None]:
        headers = signed_headers(
            subscription.secret, delivery.message_id, utc_now(), body
        )
        try:
            status = await self.sender.post(
                subscription.url, headers, body, self.timeout
            )
        except WebhookNotSent as error:
            return None, str(error)
        if 200 <= status < 300:
            return status, None
        return status, f"the receiver answered {status}"

    async def _save(
        self, delivery: WebhookDelivery, context: RunContext, **changes: object
    ) -> None:
        await self.deliveries.update(
            delivery.model_copy(update=changes), context.author
        )
