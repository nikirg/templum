from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from templum import (
    Author,
    DomainEntity,
    MemoryDatabase,
    MemoryRunOutputStore,
    Repository,
    RunService,
)
from templum.batteries.users import (
    ApiToken,
    EmailTaken,
    RoleAccessPolicy,
    User,
    UserService,
)
from templum.batteries.users.authentication import BearerTokenAuthenticator
from templum.batteries.users.router import login_router
from templum.runtime.http import (
    CurrentPrincipal,
    DependencySetup,
    RunTracker,
    TemplumAPI,
)

SETUP = Author(trigger="setup")


class Payer(DomainEntity):
    name: str


@pytest.fixture
def database() -> MemoryDatabase:
    return MemoryDatabase()


@pytest.fixture
def run_service(database: MemoryDatabase) -> RunService:
    return RunService(database, MemoryRunOutputStore())


@pytest.fixture
def user_service(database: MemoryDatabase, run_service: RunService) -> UserService:
    return UserService(
        Repository(User, database, run_service),
        Repository(ApiToken, database, run_service),
    )


@pytest.mark.asyncio
async def test_password_token_and_principal(user_service: UserService) -> None:
    user = await user_service.create_user(
        "Ann@Example.com", "secret", ["billing"], SETUP
    )

    with pytest.raises(EmailTaken):
        await user_service.create_user("ann@example.com", "other", [], SETUP)
    assert await user_service.verify_password("ann@example.com", "wrong") is None
    assert await user_service.verify_password("ann@example.com", "secret") == user
    token = await user_service.issue_token(user, SETUP)
    expired = await user_service.issue_token(user, SETUP, expires_in=timedelta(0))
    principal = await user_service.principal_for_token(token)
    assert principal is not None and principal.roles == {"billing"}
    assert await user_service.principal_for_token(expired) is None
    await user_service.revoke_token(token, SETUP)
    assert await user_service.principal_for_token(token) is None


class UsersSetup(DependencySetup):
    INJECTABLE = (UserService,)

    def __init__(self) -> None:
        database = MemoryDatabase()
        self.run_service = RunService(database, MemoryRunOutputStore())
        self.run_tracker = RunTracker(self.run_service)
        self.user_service = UserService(
            Repository(User, database, self.run_service),
            Repository(ApiToken, database, self.run_service),
        )
        self.authenticator = BearerTokenAuthenticator(self.user_service)

    async def init(self) -> None:
        await self.user_service.create_user(
            "ann@example.com", "secret", ["billing"], SETUP
        )


me_router = APIRouter()
POLICY = RoleAccessPolicy[DomainEntity](
    read_roles={"billing"},
    create_roles={"admin"},
    update_roles={"admin"},
    delete_roles={"admin"},
)


@me_router.get("/me")
async def me(caller: CurrentPrincipal) -> dict[str, bool]:
    return {"can_read": POLICY.can_read(caller, Payer(name="Aetna"))}


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(TemplumAPI(UsersSetup, [login_router, me_router])) as client:
        yield client


def test_login_and_bearer_authentication(client: TestClient) -> None:
    wrong = client.post(
        "/auth/login", json={"email": "ann@example.com", "password": "x"}
    )
    login = client.post(
        "/auth/login", json={"email": "ann@example.com", "password": "secret"}
    )
    headers = {"authorization": f"Bearer {login.json()['token']}"}

    assert wrong.status_code == 401
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers=headers).json() == {"can_read": True}
