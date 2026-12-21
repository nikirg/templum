import base64
import hashlib
import hmac
import json
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from templum import (
    Author,
    DomainEntity,
    EntityService,
    MemoryDatabase,
    MemoryRunOutputStore,
    Principal,
    Repository,
    RunContext,
    RunService,
    TransactionalEntityHandler,
    WriteRejected,
)
from templum.batteries.webhooks import (
    CheckWebhookSubscription,
    CreateWebhookDeliveries,
    DeliverWebhook,
    FakeWebhookSender,
    WebhookAccessPolicy,
    WebhookDelivery,
    WebhookSubscription,
)
from templum.batteries.webhooks.router import webhook_router
from templum.runtime.http import (
    BaseAuthenticator,
    DependencySetup,
    RunTracker,
    TemplumAPI,
)

USER = Author(user_id="clinic")
URL = "https://crm.clinic.example/hooks"


class Claim(DomainEntity):
    number: str
    status: str = "new"


class Payer(DomainEntity):
    name: str


class RejectEmptyNumber(TransactionalEntityHandler[Claim, None], on_created=True):
    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        if not entity_snapshot.number:
            raise WriteRejected("a claim needs a number")


class CallerFromHeader(BaseAuthenticator):
    async def authenticate(self, request: Request) -> Principal:
        return Principal(user_id=request.headers.get("x-user", "clinic"))


class IntegrationsMaySubscribe(WebhookAccessPolicy):
    def can_subscribe(self, principal: Principal, entity_name: str) -> bool:
        return principal.user_id != "guest"


class WebhookSetup(DependencySetup):
    INJECTABLE = (
        EntityService[WebhookSubscription],
        EntityService[WebhookDelivery],
        WebhookAccessPolicy,
    )

    def __init__(self, statuses: list[int]) -> None:
        database = MemoryDatabase()
        self.run_service = RunService(
            database, MemoryRunOutputStore(), poll_interval=timedelta(milliseconds=10)
        )
        self.run_tracker = RunTracker(self.run_service)
        self.authenticator = CallerFromHeader()
        self.claims = EntityService(Repository(Claim, database, self.run_service))
        self.payers = EntityService(Repository(Payer, database, self.run_service))
        self.claims.register_handlers(transactional_handler=RejectEmptyNumber())
        self.subscriptions = EntityService(
            Repository(WebhookSubscription, database, self.run_service)
        )
        self.deliveries = EntityService(
            Repository(WebhookDelivery, database, self.run_service)
        )
        self.sender = FakeWebhookSender(statuses)
        self.subscriptions.register_handlers(
            transactional_handler=CheckWebhookSubscription(["claim", "payer"])
        )
        self.deliveries.register_handlers(
            background_handler=DeliverWebhook(
                self.deliveries,
                self.subscriptions,
                self.sender,
                retry_delays=[timedelta(0), timedelta(0)],
            )
        )
        self.run_service.register_write_hooks(
            [CreateWebhookDeliveries(self.subscriptions, self.deliveries)]
        )
        self.webhook_access = IntegrationsMaySubscribe()


class Api:
    def __init__(self, client: TestClient, setup: WebhookSetup) -> None:
        self.client = client
        self.setup = setup

    def subscribe(self, **body: Any) -> dict[str, Any]:
        response = self.client.post(
            "/webhooks", json={"url": URL, "target_entity": "claim", **body}
        )
        assert response.status_code == 201, response.text
        return response.json()

    def write_claim(self, number: str) -> Claim:
        written = self.client.portal.call(  # type: ignore[union-attr]
            self.setup.claims.create, Claim(number=number), USER
        )
        return written.item

    def settle(self) -> None:
        self.client.portal.call(self.setup.run_service.run_until_queue_empty)  # type: ignore[union-attr]

    def deliveries(self, subscription_id: str) -> list[dict[str, Any]]:
        response = self.client.get(f"/webhooks/{subscription_id}/deliveries")
        assert response.status_code == 200
        return response.json()


def make_api(statuses: list[int]) -> Iterator[Api]:
    setups: list[WebhookSetup] = []

    def build() -> WebhookSetup:
        setups.append(WebhookSetup(statuses))
        return setups[-1]

    with TestClient(TemplumAPI(build, [webhook_router])) as client:
        yield Api(client, setups[0])


@pytest.fixture
def api() -> Iterator[Api]:
    yield from make_api([])


def verify(secret: str, headers: dict[str, str], body: bytes) -> bool:
    key = base64.b64decode(secret.removeprefix("whsec_"))
    signed = f"{headers['webhook-id']}.{headers['webhook-timestamp']}.".encode() + body
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest())
    return headers["webhook-signature"] == "v1," + expected.decode()


def test_a_write_is_posted_signed_to_its_subscription(api: Api) -> None:
    created = api.subscribe(operations=["created"])

    claim = api.write_claim("A-1")
    api.settle()

    [sent] = api.setup.sender.sent
    event = json.loads(sent.body)
    assert sent.url == URL
    assert verify(created["secret"], sent.headers, sent.body)
    assert event["type"] == "claim.created"
    assert event["data"]["id"] == str(claim.id)
    [delivery] = api.deliveries(created["subscription"]["id"])
    assert delivery["status"] == "delivered"
    assert delivery["response_status"] == 200
    assert (
        "secret"
        not in api.client.get(f"/webhooks/{created['subscription']['id']}").text
    )


def test_only_subscribed_writes_are_delivered(api: Api) -> None:
    api.subscribe(operations=["updated"])

    api.write_claim("A-1")
    api.client.portal.call(  # type: ignore[union-attr]
        api.setup.payers.create, Payer(name="Aetna"), USER
    )
    api.settle()

    assert api.setup.sender.sent == []


def test_a_rejected_write_sends_nothing(api: Api) -> None:
    api.subscribe()

    with pytest.raises(WriteRejected):
        api.write_claim("")
    api.settle()

    assert api.setup.sender.sent == []


def test_failed_attempts_are_tried_again() -> None:
    for api in make_api([500, 0]):
        created = api.subscribe()
        api.write_claim("A-1")
        api.settle()

        [delivery] = api.deliveries(created["subscription"]["id"])
        assert delivery["status"] == "delivered"
        assert delivery["attempts"] == 3
        assert len({sent.headers["webhook-id"] for sent in api.setup.sender.sent}) == 1


def test_a_delivery_fails_when_every_attempt_fails() -> None:
    for api in make_api([500, 500, 503]):
        created = api.subscribe()
        api.write_claim("A-1")
        api.settle()

        [delivery] = api.deliveries(created["subscription"]["id"])
        assert delivery["status"] == "failed"
        assert delivery["error"] == "the receiver answered 503"


def test_a_delivery_is_cancelled_when_the_subscription_is_disabled(api: Api) -> None:
    created = api.subscribe()
    subscription_id = created["subscription"]["id"]
    api.client.portal.call(api.setup.run_service.stop)  # type: ignore[union-attr]

    api.write_claim("A-1")
    api.client.patch(f"/webhooks/{subscription_id}", json={"enabled": False})
    api.settle()

    [delivery] = api.deliveries(subscription_id)
    assert delivery["status"] == "cancelled"
    assert api.setup.sender.sent == []


def test_redelivery_keeps_the_message_id(api: Api) -> None:
    created = api.subscribe()
    subscription_id = created["subscription"]["id"]
    api.write_claim("A-1")
    api.settle()
    [first] = api.deliveries(subscription_id)

    response = api.client.post(
        f"/webhooks/{subscription_id}/deliveries/{first['id']}/redeliver"
    )
    api.settle()

    assert response.status_code == 201
    first_sent, second_sent = api.setup.sender.sent
    assert first_sent.headers["webhook-id"] == second_sent.headers["webhook-id"]


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"target_entity": "user"}, "user has no webhooks"),
        ({"url": "http://crm.clinic.example/hooks"}, "must be https"),
        ({"url": "https://169.254.169.254/latest"}, "must not point inside"),
        ({"url": "https://localhost/hooks"}, "must not point at the api"),
    ],
)
def test_subscriptions_to_unknown_entities_or_inner_urls_are_rejected(
    api: Api, body: dict[str, str], reason: str
) -> None:
    response = api.client.post(
        "/webhooks", json={"url": URL, "target_entity": "claim", **body}
    )

    assert response.status_code == 422
    assert reason in response.text


def test_subscriptions_are_managed_only_by_their_creator(api: Api) -> None:
    created = api.subscribe()
    subscription_id = created["subscription"]["id"]
    stranger = {"x-user": "stranger"}

    assert (
        api.client.get(f"/webhooks/{subscription_id}", headers=stranger).status_code
        == 404
    )
    assert api.client.get("/webhooks", headers=stranger).json() == []
    assert (
        api.client.delete(f"/webhooks/{subscription_id}", headers=stranger).status_code
        == 404
    )
    guest = api.client.post(
        "/webhooks",
        json={"url": URL, "target_entity": "claim"},
        headers={"x-user": "guest"},
    )
    assert guest.status_code == 403
    assert api.client.delete(f"/webhooks/{subscription_id}").status_code == 204


def test_subscribing_is_refused_by_default() -> None:
    assert not WebhookAccessPolicy().can_subscribe(Principal(user_id="admin"), "claim")
