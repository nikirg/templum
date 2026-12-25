from collections.abc import Iterator
from typing import Annotated

import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr

from templum import BaseDependency, DependencySetup
from templum.runtime.http import (
    BaseTokenVerifier,
    DependencyInjector,
    InvalidToken,
    StaticTokenVerifier,
    TemplumAPI,
)


class TokenClaims(BaseModel):
    user_name: str


class NameVerifier(BaseTokenVerifier[TokenClaims]):
    """The token is ``name:<user name>``."""

    async def verify(self, token: str) -> TokenClaims:
        kind, _, user_name = token.partition(":")
        if kind != "name":
            raise InvalidToken("not a name token")
        return TokenClaims(user_name=user_name)


class GreetingService(BaseDependency):
    def greet(self, user_name: str) -> str:
        return f"hello {user_name}"


class AppSetup(DependencySetup):
    def __init__(self) -> None:
        token_verifier = NameVerifier()
        greeting_service = GreetingService()

        self.register(token_verifier, as_type=BaseTokenVerifier)
        self.register(greeting_service)


CurrentUser = Annotated[TokenClaims, Depends(BaseTokenVerifier.authenticate)]
Greetings = Annotated[
    GreetingService, Depends(DependencyInjector.provide(GreetingService))
]

router = APIRouter()


@router.get("/greeting")
async def get_greeting(user: CurrentUser, greetings: Greetings) -> str:
    return greetings.greet(user.user_name)


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(TemplumAPI(AppSetup, [router])) as client:
        yield client


def test_route_gets_the_claims_and_the_service(client: TestClient) -> None:
    response = client.get("/greeting", headers={"authorization": "Bearer name:ann"})

    assert response.status_code == 200
    assert response.json() == "hello ann"


@pytest.mark.parametrize("headers", [{}, {"authorization": "Bearer made-up"}])
def test_request_without_a_valid_token_is_refused(
    client: TestClient, headers: dict[str, str]
) -> None:
    response = client.get("/greeting", headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_openapi_describes_the_bearer_token(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()

    assert schema["paths"]["/greeting"]["get"]["security"] == [{"HTTPBearer": []}]


@pytest.mark.asyncio
async def test_static_token_lets_in_only_itself() -> None:
    owner = TokenClaims(user_name="local")
    verifier = StaticTokenVerifier(SecretStr("secret"), owner)

    assert await verifier.verify("secret") == owner
    for wrong in ("", "secre", "пароль"):
        with pytest.raises(InvalidToken):
            await verifier.verify(wrong)
