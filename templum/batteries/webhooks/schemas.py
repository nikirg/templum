from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from templum.batteries.webhooks.entities import WebhookSubscription
from templum.runtime.runs.run import WriteOperation


class WebhookSubscriptionCreate(BaseModel):
    url: str
    target_entity: str
    operations: list[WriteOperation] = Field(
        default_factory=lambda: list(WriteOperation)
    )
    description: str = ""


class WebhookSubscriptionUpdate(BaseModel):
    url: str | None = None
    operations: list[WriteOperation] | None = None
    enabled: bool | None = None
    description: str | None = None


class WebhookSubscriptionView(BaseModel):
    """A subscription without its secret."""

    id: UUID
    url: str
    target_entity: str
    operations: list[WriteOperation]
    enabled: bool
    description: str
    created_at: datetime | None

    @classmethod
    def of(cls, subscription: WebhookSubscription) -> "WebhookSubscriptionView":
        return cls.model_validate(subscription.model_dump())


class WebhookSubscriptionCreated(BaseModel):
    """The new subscription and its secret, shown this once."""

    subscription: WebhookSubscriptionView
    secret: str
