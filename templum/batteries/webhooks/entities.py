from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import Field

from templum.runtime.entities.entity import SystemEntity
from templum.runtime.runs.run import WriteOperation


class WebhookSubscription(SystemEntity, handlers_allowed=True):
    """An outside system that wants a POST to ``url`` on every write of
    ``target_entity`` with one of ``operations``. ``secret`` signs the requests;
    it is shown to the subscriber once, at creation."""

    url: str
    target_entity: str
    operations: list[WriteOperation] = Field(
        default_factory=lambda: list(WriteOperation)
    )
    secret: str
    enabled: bool = True
    description: str = ""


class WebhookDeliveryStatus(StrEnum):
    PENDING = "pending"
    DELIVERED = "delivered"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WebhookDelivery(SystemEntity, handlers_allowed=True):
    """One event on its way to one subscription. ``message_id`` stays the
    same when the event is delivered again, so the receiver can drop
    duplicates."""

    subscription_id: UUID
    message_id: str
    event: dict[str, Any]
    status: WebhookDeliveryStatus = WebhookDeliveryStatus.PENDING
    attempts: int = 0
    response_status: int | None = None
    error: str | None = None
    delivered_at: datetime | None = None
