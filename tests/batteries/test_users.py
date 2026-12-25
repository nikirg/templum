from datetime import timedelta
from typing import Annotated
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import APIRouter, Depends, FastAPI
from httpx2 import ASGITransport, AsyncClient

from templum import DependencySetup
from templum.batteries.postgres import PostgresPool
from templum.batteries.users import (
    EmailTaken,
    InvalidUserToken,
    User,
    UserNotFound,
    UserService,
    WrongCredentials,
)
from templum.batteries.users.repositories.postgres import (
    PostgresUserRepository,
    PostgresUserTokenRepository,
)
from templum.batteries.users.router import login_router
from templum.batteries.users.verifier import UserTokenVerifier
from templum.runtime.http import BaseTokenVerifier, DependencyInjector


@pytest_asyncio.fixture
async def users(pool: PostgresPool) -> UserService:
    async with pool.connection() as connection:
        await connection.execute("""
            CREATE TABLE users (
                id uuid PRIMARY KEY,
                email text NOT NULL UNIQUE,
                roles text[] NOT NULL,
                disabled boolean NOT NULL,
                created_at timestamptz NOT NULL,
                password_hash text NOT NULL
            );
            CREATE TABLE user_tokens (
                id uuid PRIMARY KEY,
                user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
                token_hash text NOT NULL UNIQUE,
                expires_at timestamptz NOT NULL
            );
            CREATE INDEX ON user_tokens (user_id);
        """)
    return UserService(PostgresUserRepository(pool), PostgresUserTokenRepository(pool))


@pytest.mark.asyncio
async def test_token_of_a_login_belongs_to_the_user(users: UserService) -> None:
    ann = await users.create(" Ann@Example.com", "secret", roles=["admin"])

    token = await users.login("ann@example.com ", "secret")

    found = await users.get_by_token(token)
    assert found == ann
    assert found.roles == ["admin"]
    assert "password_hash" not in found.model_dump()

    await users.logout(token)
    with pytest.raises(InvalidUserToken):
        await users.get_by_token(token)


@pytest.mark.asyncio
async def test_email_belongs_to_one_user(users: UserService) -> None:
    await users.create("ann@example.com", "secret")

    with pytest.raises(EmailTaken, match="ann@example"):
        await users.create("ANN@example.com", "another")


@pytest.mark.asyncio
async def test_wrong_credentials_give_no_token(users: UserService) -> None:
    await users.create("ann@example.com", "secret")

    for email, password in [("ann@example.com", "x"), ("bob@example.com", "secret")]:
        with pytest.raises(WrongCredentials):
            await users.login(email, password)


@pytest.mark.asyncio
async def test_disabled_user_is_out_until_enabled(users: UserService) -> None:
    ann = await users.create("ann@example.com", "secret")
    token = await users.login("ann@example.com", "secret")

    await users.disable(ann.id)
    with pytest.raises(InvalidUserToken):
        await users.get_by_token(token)
    with pytest.raises(WrongCredentials):
        await users.login("ann@example.com", "secret")

    await users.enable(ann.id)
    assert await users.get_by_token(token) == ann


@pytest.mark.asyncio
async def test_new_password_signs_the_user_out(users: UserService) -> None:
    ann = await users.create("ann@example.com", "secret")
    token = await users.login("ann@example.com", "secret")

    await users.set_password(ann.id, "changed")

    with pytest.raises(InvalidUserToken):
        await users.get_by_token(token)
    assert await users.login("ann@example.com", "changed")


@pytest.mark.asyncio
async def test_expired_token_lets_nobody_in(
    pool: PostgresPool, users: UserService
) -> None:
    await users.create("ann@example.com", "secret")
    short = UserService(
        PostgresUserRepository(pool),
        PostgresUserTokenRepository(pool),
        token_lifetime=timedelta(0),
    )

    with pytest.raises(InvalidUserToken):
        await short.get_by_token(await short.login("ann@example.com", "secret"))


@pytest.mark.asyncio
async def test_missing_user_is_an_error(users: UserService) -> None:
    with pytest.raises(UserNotFound):
        await users.set_roles(uuid4(), ["admin"])


@pytest.mark.asyncio
async def test_login_through_the_api(users: UserService) -> None:
    class AppSetup(DependencySetup):
        def __init__(self) -> None:
            token_verifier = UserTokenVerifier(users)
            self.register(users)
            self.register(token_verifier, as_type=BaseTokenVerifier)

    router = APIRouter()

    @router.get("/me")
    async def me(
        user: Annotated[User, Depends(BaseTokenVerifier.authenticate)],
    ) -> User:
        return user

    # TestClient has an event loop of its own, which the pool cannot serve.
    app = FastAPI()
    app.include_router(login_router)
    app.include_router(router)
    DependencyInjector.inject(AppSetup(), app)
    await users.create("ann@example.com", "secret")

    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as api:
        body = {"email": "ann@example.com", "password": "secret"}
        token = (await api.post("/auth/login", json=body)).json()["token"]
        me_response = await api.get("/me", headers={"authorization": f"Bearer {token}"})
        assert me_response.json()["email"] == "ann@example.com"
        wrong = await api.post("/auth/login", json=body | {"password": "x"})
        assert wrong.status_code == 401
        refused = await api.get("/me", headers={"authorization": "Bearer made-up"})
        assert refused.status_code == 401
