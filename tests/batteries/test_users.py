from datetime import timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import APIRouter, Depends, Response
from httpx2 import ASGITransport, AsyncClient

from templum import DependencySetup
from templum.batteries.integrations.connections.postgres import PostgresPool
from templum.batteries.integrations.repositories.impl.postgres import PostgresRepository
from templum.batteries.services.users import (
    EmailTaken,
    InvalidUserToken,
    User,
    UserNotFound,
    UserPassword,
    UserService,
    UserTokenNotFound,
    WrongCredentials,
)
from templum.batteries.services.users.cookie import SessionCookie
from templum.batteries.services.users.repositories.impl import postgres
from templum.batteries.services.users.repositories.impl.postgres import (
    PostgresUserRepository,
    PostgresUserTokenRepository,
)
from templum.batteries.services.users.router import login_router
from templum.batteries.services.users.verifier import UserTokenVerifier
from templum.runtime.http import BaseTokenVerifier
from tests.apis import api_with


@pytest_asyncio.fixture
async def users(pool: PostgresPool) -> UserService:
    # The tables as the docstring of the repositories gives them.
    doc = postgres.__doc__ or ""
    tables = doc[doc.index("CREATE TABLE") : doc.index("Passwords need")]
    async with pool.connection() as connection:
        await connection.execute(tables)
    return UserService(
        PostgresUserRepository(pool, User),
        PostgresRepository(pool, UserPassword),
        PostgresUserTokenRepository(pool),
    )


async def sign_in(users: UserService, email: str, password: str) -> str:
    user = await users.check_password(email, password)
    return (await users.issue_token(user.id)).token


@pytest.mark.asyncio
async def test_token_of_a_login_belongs_to_the_user(users: UserService) -> None:
    ann = await users.create(User(email=" Ann@Example.com", roles=["admin"]), "secret")

    token = await sign_in(users, "ann@example.com ", "secret")

    found = await users.get_by_token(token)
    assert found == ann
    assert found.roles == ["admin"]

    await users.logout(token)
    with pytest.raises(InvalidUserToken):
        await users.get_by_token(token)


@pytest.mark.asyncio
async def test_email_belongs_to_one_user(users: UserService) -> None:
    await users.create(User(email="ann@example.com"), "secret")

    with pytest.raises(EmailTaken, match="ann@example"):
        await users.create(User(email="ANN@example.com"), "another")


@pytest.mark.asyncio
async def test_wrong_credentials_give_no_token(users: UserService) -> None:
    await users.create(User(email="ann@example.com"), "secret")

    for email, password in [("ann@example.com", "x"), ("bob@example.com", "secret")]:
        with pytest.raises(WrongCredentials):
            await sign_in(users, email, password)


@pytest.mark.asyncio
async def test_disabled_user_is_out_until_enabled(users: UserService) -> None:
    ann = await users.create(User(email="ann@example.com"), "secret")
    token = await sign_in(users, "ann@example.com", "secret")

    ann.disabled = True
    await users.update(ann)
    with pytest.raises(InvalidUserToken):
        await users.get_by_token(token)
    with pytest.raises(WrongCredentials):
        await sign_in(users, "ann@example.com", "secret")

    ann.disabled = False
    await users.update(ann)
    assert await users.get_by_token(token) == ann


@pytest.mark.asyncio
async def test_new_password_signs_the_user_out(users: UserService) -> None:
    ann = await users.create(User(email="ann@example.com"), "secret")
    token = await sign_in(users, "ann@example.com", "secret")

    await users.set_password(ann.id, "changed")

    with pytest.raises(InvalidUserToken):
        await users.get_by_token(token)
    assert await sign_in(users, "ann@example.com", "changed")


@pytest.mark.asyncio
async def test_expired_token_lets_nobody_in(
    pool: PostgresPool, users: UserService
) -> None:
    await users.create(User(email="ann@example.com"), "secret")
    short = UserService(
        PostgresUserRepository(pool, User),
        PostgresRepository(pool, UserPassword),
        PostgresUserTokenRepository(pool),
        token_lifetime=timedelta(0),
    )

    with pytest.raises(InvalidUserToken):
        await short.get_by_token(await sign_in(short, "ann@example.com", "secret"))


@pytest.mark.asyncio
async def test_missing_user_is_an_error(users: UserService) -> None:
    with pytest.raises(UserNotFound):
        await users.update(User(email="ann@example.com"))
    with pytest.raises(UserNotFound):
        await users.set_password(uuid4(), "secret")


@pytest.mark.asyncio
async def test_user_without_a_password_signs_in_only_with_a_token(
    users: UserService,
) -> None:
    ann = await users.create(User(email="ann@example.com"))

    assert not await users.has_password(ann.id)
    with pytest.raises(WrongCredentials):
        await users.check_password(ann.email, "")
    issued = await users.issue_token(ann.id)
    assert await users.get_by_token(issued.token) == ann

    await users.set_password(ann.id, "secret")
    assert await users.check_password(ann.email, "secret") == ann
    await users.set_password(ann.id, None)
    assert not await users.has_password(ann.id)


@pytest.mark.asyncio
async def test_named_tokens_are_listed_and_revoked_one_by_one(
    users: UserService,
) -> None:
    ann = await users.create(User(email="ann@example.com"))
    session = await users.issue_token(ann.id)
    program = await users.issue_token(ann.id, timedelta(days=365), name="MCP")

    listed = await users.list_tokens(ann.id)
    assert [token.name for token in listed] == ["MCP", None]
    assert "token_hash" not in program.stored.model_dump()

    await users.revoke_token(program.stored.id)
    with pytest.raises(InvalidUserToken):
        await users.get_by_token(program.token)
    with pytest.raises(UserTokenNotFound):
        await users.get_token(program.stored.id)
    assert await users.get_by_token(session.token) == ann


class Employee(User):
    department: str


class EmployeeRepository(PostgresUserRepository[Employee]): ...


@pytest.mark.asyncio
async def test_product_adds_fields_to_the_user(
    pool: PostgresPool, users: UserService
) -> None:
    async with pool.connection() as connection:
        await connection.execute("""
            CREATE TABLE employees (LIKE users INCLUDING ALL, department text NOT NULL);
            ALTER TABLE user_passwords DROP CONSTRAINT user_passwords_id_fkey;
            ALTER TABLE user_tokens DROP CONSTRAINT user_tokens_user_id_fkey;
        """)
    for repository in (
        EmployeeRepository(pool),
        PostgresUserRepository(pool, Employee),
    ):
        employees = UserService(
            repository,
            PostgresRepository(pool, UserPassword),
            PostgresUserTokenRepository(pool),
        )
        email = f"{uuid4()}@example.com"
        ann = await employees.create(Employee(email=email, department="legal"), "s")
        found = await employees.check_password(email, "s")
        assert found == ann
        assert found.department == "legal"


@pytest.mark.asyncio
async def test_browser_is_known_by_its_cookie(users: UserService) -> None:
    session_cookie = SessionCookie(is_secure=False)

    class AppSetup(DependencySetup):
        def __init__(self) -> None:
            token_verifier = UserTokenVerifier(users, session_cookie)
            self.register(token_verifier, as_type=BaseTokenVerifier)

    router = APIRouter()

    @router.post("/enter")
    async def enter(response: Response, is_remembered: bool) -> None:
        session_cookie.set(
            response, await users.issue_token(ann.id, timedelta(hours=1)), is_remembered
        )

    @router.get("/me")
    async def me(user: User = Depends(BaseTokenVerifier.authenticate)) -> User:
        return user

    @router.post("/leave")
    async def leave(response: Response) -> None:
        session_cookie.clear(response)

    ann = await users.create(User(email="ann@example.com"))
    app = api_with(AppSetup(), router)
    client = AsyncClient(transport=ASGITransport(app), base_url="http://test")
    async with app.router.lifespan_context(app), client as api:
        assert (await api.get("/me")).status_code == 401
        brief = await api.post("/enter", params={"is_remembered": False})
        assert "HttpOnly" in brief.headers["set-cookie"]
        assert "Max-Age" not in brief.headers["set-cookie"]
        kept = await api.post("/enter", params={"is_remembered": True})
        assert "Max-Age=3600" in kept.headers["set-cookie"]
        assert (await api.get("/me")).json()["email"] == ann.email
        # The header wins: a program says who it is on purpose.
        wrong = {"authorization": "Bearer made-up"}
        assert (await api.get("/me", headers=wrong)).status_code == 401
        await api.post("/leave")
        assert (await api.get("/me")).status_code == 401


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
        user: User = Depends(BaseTokenVerifier.authenticate),
    ) -> User:
        return user

    # TestClient has an event loop of its own, which the pool cannot serve.
    app = api_with(AppSetup(), login_router, router)
    await users.create(User(email="ann@example.com"), "secret")

    client = AsyncClient(transport=ASGITransport(app), base_url="http://test")
    async with app.router.lifespan_context(app), client as api:
        body = {"email": "ann@example.com", "password": "secret"}
        token = (await api.post("/auth/login", json=body)).json()["token"]
        me_response = await api.get("/me", headers={"authorization": f"Bearer {token}"})
        assert me_response.json()["email"] == "ann@example.com"
        wrong = await api.post("/auth/login", json=body | {"password": "x"})
        assert wrong.status_code == 401
        refused = await api.get("/me", headers={"authorization": "Bearer made-up"})
        assert refused.status_code == 401
