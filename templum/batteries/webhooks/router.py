from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status

from templum.batteries.webhooks.access import WebhookAccessPolicy
from templum.batteries.webhooks.entities import WebhookDelivery, WebhookSubscription
from templum.batteries.webhooks.schemas import (
    WebhookSubscriptionCreate,
    WebhookSubscriptionCreated,
    WebhookSubscriptionUpdate,
    WebhookSubscriptionView,
)
from templum.batteries.webhooks.signature import new_secret
from templum.runtime.entities.access import Principal
from templum.runtime.entities.errors import AccessDenied, EntityNotFound
from templum.runtime.entities.service import EntityService
from templum.runtime.http.dependencies import (
    CurrentPrincipal,
    DependencyInjector,
    current_principal,
)

Subscriptions = Annotated[
    EntityService[WebhookSubscription],
    Depends(DependencyInjector.provide(EntityService[WebhookSubscription])),
]
Deliveries = Annotated[
    EntityService[WebhookDelivery],
    Depends(DependencyInjector.provide(EntityService[WebhookDelivery])),
]
Access = Annotated[
    WebhookAccessPolicy, Depends(DependencyInjector.provide(WebhookAccessPolicy))
]

webhook_router = APIRouter(
    prefix="/webhooks", tags=["webhooks"], dependencies=[Depends(current_principal)]
)
"""``/webhooks``: subscriptions, their deliveries and delivering again.
Ready-made, like the runs router; the setup lists
``EntityService[WebhookSubscription]``, ``EntityService[WebhookDelivery]``
and ``WebhookAccessPolicy`` in ``INJECTABLE``."""


async def _managed(
    subscription_id: UUID,
    subscriptions: EntityService[WebhookSubscription],
    access: WebhookAccessPolicy,
    caller: Principal,
) -> WebhookSubscription:
    subscription = await subscriptions.get(subscription_id)
    if subscription is None or not access.can_manage(caller, subscription):
        raise EntityNotFound(f"webhook subscription {subscription_id}")
    return subscription


@webhook_router.post("", status_code=status.HTTP_201_CREATED)
async def create_subscription(
    body: WebhookSubscriptionCreate,
    subscriptions: Subscriptions,
    access: Access,
    caller: CurrentPrincipal,
) -> WebhookSubscriptionCreated:
    if not access.can_subscribe(caller, body.target_entity):
        raise AccessDenied(f"subscribing to {body.target_entity} is not allowed")
    written = await subscriptions.create(
        WebhookSubscription(**body.model_dump(), secret=new_secret()),
        caller.as_author(),
    )
    return WebhookSubscriptionCreated(
        subscription=WebhookSubscriptionView.of(written.item),
        secret=written.item.secret,
    )


@webhook_router.get("")
async def find_subscriptions(
    subscriptions: Subscriptions,
    access: Access,
    caller: CurrentPrincipal,
    limit: int = 50,
    offset: int = 0,
) -> list[WebhookSubscriptionView]:
    """A page of subscriptions with the ones the caller may not manage left
    out, so it may hold fewer than ``limit``."""
    found = await subscriptions.find(limit=limit, offset=offset)
    return [
        WebhookSubscriptionView.of(subscription)
        for subscription in found
        if access.can_manage(caller, subscription)
    ]


@webhook_router.get("/{subscription_id}")
async def get_subscription(
    subscription_id: UUID,
    subscriptions: Subscriptions,
    access: Access,
    caller: CurrentPrincipal,
) -> WebhookSubscriptionView:
    subscription = await _managed(subscription_id, subscriptions, access, caller)
    return WebhookSubscriptionView.of(subscription)


@webhook_router.patch("/{subscription_id}")
async def update_subscription(
    subscription_id: UUID,
    body: WebhookSubscriptionUpdate,
    subscriptions: Subscriptions,
    access: Access,
    caller: CurrentPrincipal,
) -> WebhookSubscriptionView:
    await _managed(subscription_id, subscriptions, access, caller)
    written = await subscriptions.update_fields(
        subscription_id, body.model_dump(exclude_none=True), caller.as_author()
    )
    return WebhookSubscriptionView.of(written.item)


@webhook_router.delete("/{subscription_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_subscription(
    subscription_id: UUID,
    subscriptions: Subscriptions,
    access: Access,
    caller: CurrentPrincipal,
) -> None:
    await _managed(subscription_id, subscriptions, access, caller)
    await subscriptions.delete(subscription_id, caller.as_author())


@webhook_router.get("/{subscription_id}/deliveries")
async def find_deliveries(
    subscription_id: UUID,
    subscriptions: Subscriptions,
    deliveries: Deliveries,
    access: Access,
    caller: CurrentPrincipal,
    limit: int = 50,
    offset: int = 0,
) -> list[WebhookDelivery]:
    """Deliveries of the subscription, oldest first."""
    await _managed(subscription_id, subscriptions, access, caller)
    return await deliveries.find(
        {"subscription_id": subscription_id}, limit=limit, offset=offset
    )


@webhook_router.post(
    "/{subscription_id}/deliveries/{delivery_id}/redeliver",
    status_code=status.HTTP_201_CREATED,
)
async def redeliver(
    subscription_id: UUID,
    delivery_id: UUID,
    subscriptions: Subscriptions,
    deliveries: Deliveries,
    access: Access,
    caller: CurrentPrincipal,
) -> WebhookDelivery:
    """A new delivery of the same event with the same ``message_id``."""
    await _managed(subscription_id, subscriptions, access, caller)
    delivery = await deliveries.get(delivery_id)
    if delivery is None or delivery.subscription_id != subscription_id:
        raise EntityNotFound(f"webhook delivery {delivery_id}")
    written = await deliveries.create(
        WebhookDelivery(
            subscription_id=subscription_id,
            message_id=delivery.message_id,
            event=delivery.event,
        ),
        caller.as_author(),
    )
    return written.item
