from collections.abc import Iterator
from typing import Annotated

import pytest
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.testclient import TestClient
from pydantic import BaseModel

from templum import (
    Author,
    DomainEntity,
    EntityNotFound,
    EntityService,
    MemoryDatabase,
    MemoryRunOutputStore,
    Principal,
    Query,
    QueryContext,
    QueryHandler,
    QueryService,
    Repository,
    RunService,
)
from templum.runtime.http import (
    BaseAuthenticator,
    CurrentPrincipal,
    DependencyInjector,
    DependencySetup,
    RunTracker,
    TemplumAPI,
)


class Rule(DomainEntity):
    host: str
    pack: str


class PacksForUrl(Query):
    url: str


class Packs(BaseModel):
    packs: list[str]
    asked_by: str


class MatchPacks(QueryHandler[PacksForUrl, Packs]):
    """Which packs apply to a url: a computation over the rules, not a filter."""

    def __init__(self, rules: EntityService[Rule]) -> None:
        self.rules = rules

    async def run(self, query: PacksForUrl, context: QueryContext) -> Packs:
        host = query.url.split("/")[2] if "//" in query.url else query.url
        matched = [r.pack for r in await self.rules.find() if host.endswith(r.host)]
        if not matched:
            raise EntityNotFound(f"no pack for {host}")
        return Packs(packs=matched, asked_by=context.author.user_id or "")


class HeaderAuthenticator(BaseAuthenticator):
    async def authenticate(self, request: Request) -> Principal:
        user_id = request.headers.get("x-user")
        if user_id is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
        return Principal(user_id=user_id)


PacksQuery = Annotated[
    QueryService[PacksForUrl, Packs],
    Depends(DependencyInjector.provide(QueryService[PacksForUrl, Packs])),
]
router = APIRouter(prefix="/packs")


@router.get("")
async def packs_for_url(
    url: str, principal: CurrentPrincipal, packs: PacksQuery
) -> Packs:
    return await packs.ask(PacksForUrl(url=url), principal.as_author())


class SetupForTests(DependencySetup):
    INJECTABLE = (QueryService[PacksForUrl, Packs],)

    def __init__(self) -> None:
        database = MemoryDatabase()
        self.run_service = RunService(database, MemoryRunOutputStore())
        self.run_tracker = RunTracker(self.run_service)
        self.authenticator = HeaderAuthenticator()
        self.rule_service = EntityService(Repository(Rule, database, self.run_service))
        self.packs_query = QueryService(MatchPacks(self.rule_service))

    async def init(self) -> None:
        await self.rule_service.create(
            Rule(host="shop.example.com", pack="shop"), SYSTEM
        )


SYSTEM = Author(user_id="system")


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(TemplumAPI(SetupForTests, [router])) as client:
        yield client


def test_handler_knows_its_query() -> None:
    assert MatchPacks.query_type is PacksForUrl


@pytest.mark.asyncio
async def test_service_asks_the_handler_as_the_author() -> None:
    database = MemoryDatabase()
    rules = EntityService(
        Repository(Rule, database, RunService(database, MemoryRunOutputStore()))
    )
    await rules.create(Rule(host="example.com", pack="shop"), SYSTEM)

    answer = await QueryService(MatchPacks(rules)).ask(
        PacksForUrl(url="https://shop.example.com/products"), Author(user_id="ann")
    )

    assert answer == Packs(packs=["shop"], asked_by="ann")


def test_a_route_asks_the_query_injected_by_its_type(client: TestClient) -> None:
    found = client.get(
        "/packs",
        params={"url": "https://shop.example.com/x"},
        headers={"x-user": "ann"},
    )
    missing = client.get(
        "/packs", params={"url": "https://other.org/"}, headers={"x-user": "ann"}
    )

    assert found.status_code == status.HTTP_200_OK, found.text
    assert found.json() == {"packs": ["shop"], "asked_by": "ann"}
    assert missing.status_code == status.HTTP_404_NOT_FOUND
