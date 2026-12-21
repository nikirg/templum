from collections.abc import Iterator
from datetime import timedelta
from typing import Annotated, Any
from uuid import UUID

import pytest
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.testclient import TestClient
from pydantic import BaseModel

from templum import (
    AccessDenied,
    AccessPolicy,
    Author,
    DomainEntity,
    EntityHandler,
    EntityNotFound,
    EntityService,
    MemoryDatabase,
    MemoryRunOutputStore,
    Principal,
    Repository,
    Run,
    RunAccessPolicy,
    RunContext,
    RunService,
    TransactionalEntityHandler,
    WriteRejected,
)
from templum.runtime.http import (
    BaseAuthenticator,
    CurrentPrincipal,
    DependencyInjector,
    DependencySetup,
    EntityPage,
    EntityResponse,
    EntityWriteResponse,
    RunTracker,
    TemplumAPI,
    WriteRequest,
)


class Payer(DomainEntity):
    name: str
    owner_id: str


class Claim(DomainEntity):
    payer_id: UUID
    number: str
    amount: int = 0
    status: str = "new"


class PayerCreate(BaseModel):
    name: str


class ClaimCreate(BaseModel):
    number: str
    amount: int = 0


class ClaimUpdate(BaseModel):
    amount: int


class ClaimChecked(BaseModel):
    number: str


class CheckClaim(EntityHandler[Claim, ClaimChecked], on_created=True):
    def __init__(self, claims: EntityService[Claim]) -> None:
        self.claims = claims

    async def run(self, entity_snapshot: Claim, context: RunContext) -> ClaimChecked:
        with context.progress.step("check", "Check the claim"):
            await self.claims.update_fields(
                entity_snapshot.id, {"status": "checked"}, context.author
            )
        return ClaimChecked(number=entity_snapshot.number)


class RejectNegativeAmount(
    TransactionalEntityHandler[Claim, None], on_updated=(Claim.amount,)
):
    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        if entity_snapshot.amount < 0:
            raise WriteRejected("amount must not be negative")


class PayerAccess(AccessPolicy[Payer]):
    def can_create(self, principal: Principal, entity: Payer) -> bool:
        return principal.user_id != "guest"

    def can_update(self, principal: Principal, current: Payer, updated: Payer) -> bool:
        return False

    def can_delete(self, principal: Principal, current: Payer) -> bool:
        return False

    def read_filter(self, principal: Principal) -> dict[str, Any] | None:
        return {"owner_id": principal.user_id}


class HeaderAuthenticator(BaseAuthenticator):
    async def authenticate(self, request: Request) -> Principal:
        user_id = request.headers.get("x-user")
        if user_id is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
        return Principal(user_id=user_id)


Payers = Annotated[
    EntityService[Payer], Depends(DependencyInjector.provide(EntityService[Payer]))
]
Claims = Annotated[
    EntityService[Claim], Depends(DependencyInjector.provide(EntityService[Claim]))
]
Runs = Annotated[RunTracker, Depends(DependencyInjector.provide(RunTracker))]

payer_access = PayerAccess()
payer_router = APIRouter(prefix="/payers", tags=["payers"])
claim_router = APIRouter(prefix="/payers/{payer_id}/claims", tags=["claims"])


async def readable_payer(
    payers: EntityService[Payer], payer_id: UUID, principal: Principal
) -> Payer:
    payer = await payers.get(payer_id)
    if payer is None or not payer_access.can_read(principal, payer):
        raise EntityNotFound(f"payer {payer_id}")
    return payer


@payer_router.post("", status_code=status.HTTP_201_CREATED)
async def create_payer(
    body: WriteRequest[PayerCreate],
    principal: CurrentPrincipal,
    payers: Payers,
    runs: Runs,
) -> EntityWriteResponse[Payer]:
    payer = Payer(name=body.data.name, owner_id=principal.user_id)
    if not payer_access.can_create(principal, payer):
        raise AccessDenied("creating payers is not allowed")
    written = await payers.create(payer, principal.as_author(), body.options)
    return EntityWriteResponse(
        item=written.item, runs=await runs.wait(written.runs, body.wait)
    )


@claim_router.post("", status_code=status.HTTP_201_CREATED)
async def create_claim(
    payer_id: UUID,
    body: WriteRequest[ClaimCreate],
    principal: CurrentPrincipal,
    payers: Payers,
    claims: Claims,
    runs: Runs,
) -> EntityWriteResponse[Claim]:
    await readable_payer(payers, payer_id, principal)
    claim = Claim(payer_id=payer_id, **body.data.model_dump())
    written = await claims.create(claim, principal.as_author(), body.options)
    return EntityWriteResponse(
        item=written.item, runs=await runs.wait(written.runs, body.wait)
    )


@claim_router.get("")
async def list_claims(
    payer_id: UUID, principal: CurrentPrincipal, payers: Payers, claims: Claims
) -> EntityPage[Claim]:
    await readable_payer(payers, payer_id, principal)
    return EntityPage(items=await claims.find({"payer_id": payer_id}))


async def claim_of_payer(
    claims: EntityService[Claim], payer_id: UUID, claim_id: UUID
) -> Claim:
    claim = await claims.get(claim_id)
    if claim is None or claim.payer_id != payer_id:
        raise EntityNotFound(f"claim {claim_id}")
    return claim


@claim_router.get("/{claim_id}")
async def read_claim(
    payer_id: UUID,
    claim_id: UUID,
    principal: CurrentPrincipal,
    payers: Payers,
    claims: Claims,
    runs: Runs,
) -> EntityResponse[Claim]:
    await readable_payer(payers, payer_id, principal)
    claim = await claim_of_payer(claims, payer_id, claim_id)
    return EntityResponse(item=claim, processing=await runs.processing(claim))


@claim_router.patch("/{claim_id}")
async def update_claim(
    payer_id: UUID,
    claim_id: UUID,
    body: WriteRequest[ClaimUpdate],
    principal: CurrentPrincipal,
    payers: Payers,
    claims: Claims,
    runs: Runs,
) -> EntityWriteResponse[Claim]:
    await readable_payer(payers, payer_id, principal)
    claim = await claim_of_payer(claims, payer_id, claim_id)
    updated = claim.model_copy(update=body.data.model_dump())
    written = await claims.update(updated, principal.as_author(), body.options)
    return EntityWriteResponse(
        item=written.item, runs=await runs.wait(written.runs, body.wait)
    )


ANN = {"x-user": "ann"}
BOB = {"x-user": "bob"}
ENG = {"x-user": "eng"}


class SetupForTests(DependencySetup):
    INJECTABLE = (EntityService[Payer], EntityService[Claim])

    def __init__(self) -> None:
        database = MemoryDatabase()
        self.run_service = RunService(
            database,
            MemoryRunOutputStore(),
            poll_interval=timedelta(milliseconds=10),
            output_flush_interval=timedelta(milliseconds=10),
        )
        self.run_tracker = RunTracker(self.run_service)
        self.authenticator = HeaderAuthenticator()
        self.payer_service = EntityService(
            Repository(Payer, database, self.run_service)
        )
        self.claim_service = EntityService(
            Repository(Claim, database, self.run_service)
        )
        self.claim_service.register_handlers(
            transactional_handler=RejectNegativeAmount(),
            background_handler=CheckClaim(self.claim_service),
        )


@pytest.fixture
def client() -> Iterator[TestClient]:
    api = TemplumAPI(SetupForTests, [payer_router, claim_router])
    with TestClient(api) as client:
        yield client


def create_payer_of_ann(client: TestClient) -> str:
    response = client.post("/payers", json={"data": {"name": "Aetna"}}, headers=ANN)
    assert response.status_code == 201, response.text
    return response.json()["item"]["id"]


def post_claim(client: TestClient, payer_id: str) -> dict[str, Any]:
    body = {"data": {"number": "c-1"}, "wait": 2}
    response = client.post(f"/payers/{payer_id}/claims", json=body, headers=ANN)
    assert response.status_code == 201, response.text
    return response.json()


def test_nested_create_waits_for_runs_and_read_shows_processing(
    client: TestClient,
) -> None:
    payer_id = create_payer_of_ann(client)

    written = post_claim(client, payer_id)
    claim_id = written["item"]["id"]
    read = client.get(f"/payers/{payer_id}/claims/{claim_id}", headers=ANN).json()

    assert [(run["status"], run["result"]) for run in written["runs"]] == [
        ("done", {"number": "c-1"})
    ]
    assert written["item"]["payer_id"] == payer_id
    assert read["item"]["status"] == "checked"
    assert read["processing"]["status"] == "done"


def test_children_of_a_parent_the_caller_cannot_read_are_missing(
    client: TestClient,
) -> None:
    payer_id = create_payer_of_ann(client)
    claim_id = post_claim(client, payer_id)["item"]["id"]
    other_payer_id = create_payer_of_ann(client)
    foreign_path = f"/payers/{other_payer_id}/claims/{claim_id}"

    listed = client.get(f"/payers/{payer_id}/claims", headers=ANN).json()

    assert client.get(f"/payers/{payer_id}/claims", headers=BOB).status_code == 404
    assert client.get(foreign_path, headers=ANN).status_code == 404
    assert [claim["id"] for claim in listed["items"]] == [claim_id]


def test_runtime_errors_become_status_codes(client: TestClient) -> None:
    payer_id = create_payer_of_ann(client)
    claim_id = post_claim(client, payer_id)["item"]["id"]
    path = f"/payers/{payer_id}/claims/{claim_id}"

    guest = client.post(
        "/payers", json={"data": {"name": "X"}}, headers={"x-user": "guest"}
    )
    rejected = client.patch(path, json={"data": {"amount": -5}}, headers=ANN)
    invalid = client.patch(path, json={"data": {"amount": "many"}}, headers=ANN)
    accepted = client.patch(path, json={"data": {"amount": 5}}, headers=ANN)

    assert client.get("/runs").status_code == 401
    assert guest.status_code == 403
    assert rejected.status_code == 422
    assert rejected.json() == {"detail": "amount must not be negative"}
    assert invalid.status_code == 422
    assert accepted.status_code == 200
    assert accepted.json()["item"]["amount"] == 5


def test_runs_router(client: TestClient) -> None:
    payer_id = create_payer_of_ann(client)
    written = post_claim(client, payer_id)
    run_id = written["runs"][0]["id"]

    listed = client.get(
        "/runs", params={"entity_id": written["item"]["id"]}, headers=ANN
    ).json()
    tree = client.get(f"/runs/{run_id}/tree", headers=ANN).json()
    progress = client.get(f"/runs/{run_id}/progress", headers=ANN).json()
    retried = client.post(f"/runs/{run_id}/retry", headers=ANN)
    cancelled = client.post(f"/runs/{run_id}/cancel", headers=ANN)

    assert [run["id"] for run in listed["items"]] == [run_id]
    assert tree["finished"] is True
    assert [step["status"] for step in progress["items"]] == ["running", "done"]
    assert retried.status_code == 409
    assert cancelled.json()["status"] == "done"
    assert client.get("/runs/metrics", headers=ANN).status_code == 403
    assert client.get(f"/runs/{payer_id}", headers=ANN).status_code == 404


def test_runs_of_another_user_are_missing(client: TestClient) -> None:
    written = post_claim(client, create_payer_of_ann(client))
    run_id = written["runs"][0]["id"]

    listed = client.get(
        "/runs", params={"entity_id": written["item"]["id"]}, headers=BOB
    ).json()

    assert listed["items"] == []
    for path in ("", "/tree", "/progress", "/stream"):
        assert client.get(f"/runs/{run_id}{path}", headers=BOB).status_code == 404
    for action in ("cancel", "retry"):
        assert client.post(f"/runs/{run_id}/{action}", headers=BOB).status_code == 404


class EngineerRunAccess(RunAccessPolicy):
    def can_read(self, principal: Principal, run: Run, origin: Author) -> bool:
        return principal.user_id == "eng" or super().can_read(principal, run, origin)

    def can_cancel(self, principal: Principal, run: Run, origin: Author) -> bool:
        return super().can_read(principal, run, origin)

    def can_read_metrics(self, principal: Principal) -> bool:
        return principal.user_id == "eng"


def test_run_access_policy_of_the_api() -> None:
    api = TemplumAPI(
        SetupForTests, [payer_router, claim_router], run_access=EngineerRunAccess()
    )
    with TestClient(api) as client:
        written = post_claim(client, create_payer_of_ann(client))
        run_id = written["runs"][0]["id"]

        read = client.get(f"/runs/{run_id}", headers=ENG)
        cancelled = client.post(f"/runs/{run_id}/cancel", headers=ENG)
        metrics = client.get("/runs/metrics", headers=ENG)

    assert read.json()["id"] == run_id
    assert cancelled.status_code == 403
    assert metrics.json()["queued"] == 0
