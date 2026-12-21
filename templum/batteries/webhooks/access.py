from templum.batteries.webhooks.entities import WebhookSubscription
from templum.runtime.entities.access import Principal


class WebhookAccessPolicy:
    """Who may subscribe to what and manage which subscriptions through
    ``/webhooks``.

    A subscription receives every write of its entity, past the entity's own
    access policy, so subscribing is refused to everyone by default: a
    product subclasses the policy and overrides ``can_subscribe`` (to admins,
    to an integration role). A caller manages only the subscriptions it
    created; a subscription it may not manage is answered as missing.
    """

    def can_subscribe(self, principal: Principal, entity_name: str) -> bool:
        return False

    def can_manage(
        self, principal: Principal, subscription: WebhookSubscription
    ) -> bool:
        created_by = subscription.created_by
        return created_by is not None and created_by.user_id == principal.user_id
