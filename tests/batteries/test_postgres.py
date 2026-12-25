import asyncio
from datetime import UTC, datetime
from enum import Enum
from uuid import UUID, uuid4

import asyncpg
import pytest
import pytest_asyncio
from pydantic import BaseModel, Field

from templum import ItemNotFound
from templum.batteries.postgres import PostgresConfig, PostgresPool, PostgresRepository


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


class UserRepository(PostgresRepository[User]):
    table = "users"


class MeetingRepository(PostgresRepository[Meeting]):
    table = "meetings"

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

    with pytest.raises(asyncpg.UniqueViolationError):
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


def test_repository_without_a_table_or_an_id_is_refused_at_import() -> None:
    with pytest.raises(TypeError, match="must name its table"):

        class NoTable(PostgresRepository[User]): ...

    with pytest.raises(TypeError, match="Place has no field id"):

        class NoId(PostgresRepository[Place]):
            table = "places"
