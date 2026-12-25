import asyncio
from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from pydantic import BaseModel, ConfigDict, Field, create_model

from templum import ItemAlreadyExists, ItemNotFound
from templum.batteries.integrations.connections.postgres import (
    PostgresConfig,
    PostgresPool,
)
from templum.batteries.integrations.repositories.impl.postgres import PostgresRepository
from templum.runtime.stored_name import stored_name


class Status(Enum):
    NEW = "new"
    DONE = "done"


class User(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    name: str


class Place(BaseModel):
    city: str
    opened_at: datetime


class Meeting(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    user_id: UUID
    starts_at: datetime
    status: Status = Status.NEW
    tags: list[str] = []
    place: Place | None = None


class MeetingWithUser(Meeting):
    user: User


class UserRepository(PostgresRepository[User]): ...


class MeetingRepository(PostgresRepository[Meeting]):
    async def list_with_users(self) -> list[MeetingWithUser]:
        return await self._fetch_as(
            MeetingWithUser,
            """
            SELECT m.*, to_jsonb(u) AS "user"
            FROM meetings m JOIN users u ON u.id = m.user_id
            """,
        )


NOON = datetime(2026, 12, 25, 12, tzinfo=UTC)


@pytest_asyncio.fixture
async def users(pool: PostgresPool) -> UserRepository:
    async with pool.connection() as connection:
        await connection.execute("""
            CREATE TABLE users (id uuid PRIMARY KEY, name text NOT NULL);
            CREATE TABLE meetings (
                id uuid PRIMARY KEY,
                user_id uuid NOT NULL REFERENCES users,
                starts_at timestamptz NOT NULL,
                status text NOT NULL,
                tags text[] NOT NULL,
                place jsonb
            )
        """)
    return UserRepository(pool)


@pytest.mark.asyncio
async def test_item_is_read_as_it_was_written(
    pool: PostgresPool, users: UserRepository
) -> None:
    meetings = MeetingRepository(pool)
    ann = User(name="Ann")
    await users.create(ann)
    meeting = Meeting(
        user_id=ann.id,
        starts_at=NOON,
        tags=["a", "b"],
        place=Place(city="Riga", opened_at=NOON),
    )

    await meetings.create(meeting)
    assert await meetings.get(meeting.id) == meeting

    changed = meeting.model_copy(update={"status": Status.DONE, "place": None})
    await meetings.update(changed)
    assert await meetings.get(meeting.id) == changed

    [joined] = await meetings.list_with_users()
    assert joined.user == ann

    await meetings.delete(meeting.id)
    assert await meetings.get(meeting.id) is None


@pytest.mark.asyncio
async def test_pages_and_many_ids(users: UserRepository) -> None:
    created = sorted((User(name=str(n)) for n in range(5)), key=lambda user: user.id)
    for user in created:
        await users.create(user)

    assert await users.get_page(limit=2, offset=2) == created[2:4]
    found = await users.get_many([created[0].id, uuid4(), created[4].id])
    assert {user.name for user in found} == {created[0].name, created[4].name}


@pytest.mark.asyncio
async def test_update_of_a_missing_item_is_an_error(users: UserRepository) -> None:
    with pytest.raises(ItemNotFound, match="users"):
        await users.update(User(name="Nobody"))


@pytest.mark.asyncio
async def test_failed_transaction_leaves_nothing(
    pool: PostgresPool, users: UserRepository
) -> None:
    ann, bob = User(name="Ann"), User(name="Bob")
    await users.create(ann)

    with pytest.raises(ItemAlreadyExists, match="already exists"):
        async with pool.transaction():
            await users.create(bob)
            await users.create(ann)

    assert await users.get_page() == [ann]


@pytest.mark.asyncio
async def test_failed_nested_transaction_keeps_the_outer_one(
    pool: PostgresPool, users: UserRepository
) -> None:
    ann = User(name="Ann")

    async with pool.transaction():
        await users.create(ann)
        with pytest.raises(OSError):
            async with pool.transaction():
                await users.create(User(name="Bob"))
                raise OSError
        assert await users.get_page() == [ann]

    assert await users.get_page() == [ann]


@pytest.mark.asyncio
async def test_transaction_refuses_queries_of_other_tasks(
    pool: PostgresPool, users: UserRepository
) -> None:
    async with pool.transaction():
        with pytest.raises(RuntimeError, match="cannot run in other tasks"):
            await asyncio.gather(users.get_page())


@pytest.mark.asyncio
async def test_task_that_outlives_the_transaction_uses_the_pool(
    pool: PostgresPool, users: UserRepository
) -> None:
    committed = asyncio.Event()

    async def read_later() -> list[User]:
        await committed.wait()
        return await users.get_page()

    async with pool.transaction():
        await users.create(User(name="Ann"))
        reading = asyncio.create_task(read_later())
    committed.set()

    assert [user.name for user in await reading] == ["Ann"]


@pytest.mark.asyncio
async def test_pool_outside_the_setup_says_what_is_wrong() -> None:
    with pytest.raises(RuntimeError, match="register it in the setup"):
        await UserRepository(PostgresPool(PostgresConfig())).get_page()


@pytest.mark.asyncio
async def test_repository_without_a_class(
    pool: PostgresPool, users: UserRepository
) -> None:
    repository = PostgresRepository(pool, User)
    ann = User(name="Ann")
    await repository.create(ann)

    assert await repository.get(ann.id) == ann
    assert await users.get(ann.id) == ann


def test_repository_without_a_model_or_an_id_is_refused() -> None:
    pool = PostgresPool(PostgresConfig())

    with pytest.raises(TypeError, match="name the model"):
        PostgresRepository(pool)
    with pytest.raises(TypeError, match="Place has no field id"):
        PostgresRepository(pool, Place)
    with pytest.raises(TypeError, match="Place has no field id"):

        class NoId(PostgresRepository[Place]): ...


@pytest.mark.asyncio
async def test_sql_in_a_value_is_stored_as_text(users: UserRepository) -> None:
    hostile = User(name="x'); DROP TABLE meetings; DROP TABLE users; --")
    await users.create(hostile)
    await users.update(hostile)

    assert await users.get_page() == [hostile]


def test_field_that_cannot_be_a_column_is_refused() -> None:
    fields: dict[str, Any] = {"id": (UUID, ...), 'a") VALUES (1); --': (str, "")}
    model = create_model("Dynamic", **fields)

    with pytest.raises(TypeError, match="cannot name a column"):
        PostgresRepository(PostgresPool(PostgresConfig()), model)


def test_table_cannot_be_renamed() -> None:
    with pytest.raises(TypeError, match="named after the model"):

        class Renamed(PostgresRepository[User]):
            table = "people"


@pytest.mark.parametrize(
    ("model", "table"),
    [
        ("Document", "documents"),
        ("UserToken", "user_tokens"),
        ("HTTPLog", "http_logs"),
        ("Category", "categories"),
        ("Analysis", "analyses"),
        ("Day", "days"),
        ("Address", "addresses"),
        ("Batch", "batches"),
        ("Status", "statuses"),
        ("CountWords", "count_words"),
    ],
)
def test_table_is_named_after_the_model(model: str, table: str) -> None:
    assert stored_name(create_model(model)) == table


def test_title_of_the_model_names_the_table() -> None:
    class StoredUser(BaseModel):
        model_config = ConfigDict(title="Portal user")

    assert stored_name(StoredUser) == "portal_users"
