"""Run against a real Redis: ``TEMPLUM_TEST_REDIS_URL`` (kvrocks needs
``?protocol=2``); each test keeps its keys under a prefix of its own."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from uuid import uuid4

import pytest
import pytest_asyncio
from pydantic import BaseModel, Field
from redis.asyncio import Redis

from templum import (
    AnyOf,
    Author,
    DomainEntity,
    EntityHandler,
    EntityService,
    Has,
    MemoryDatabase,
    MemoryRunOutputStore,
    OwnedBy,
    Ref,
    ReferenceViolation,
    Refs,
    Repository,
    Retention,
    RetentionLoop,
    RunContext,
    RunService,
)
from templum.batteries.redis import RedisDatabase
from templum.runtime.storage.base import Column, ColumnType

REDIS_URL = os.environ.get("TEMPLUM_TEST_REDIS_URL")
pytestmark = pytest.mark.skipif(
    REDIS_URL is None, reason="TEMPLUM_TEST_REDIS_URL is not set"
)
USER = Author(user_id="u-1")


@pytest_asyncio.fixture
async def redis() -> AsyncIterator[RedisDatabase]:
    assert REDIS_URL is not None
    client = Redis.from_url(REDIS_URL)
    prefix = f"templum-test:{uuid4().hex}"
    yield RedisDatabase(client, key_prefix=prefix)
    keys = [key async for key in client.scan_iter(f"{prefix}:*")]
    if keys:
        await client.delete(*keys)
    await client.aclose()


class Chat(DomainEntity):
    title: str


class Mood(StrEnum):
    CALM = "calm"
    BUSY = "busy"


class Place(BaseModel):
    room: str


class Presence(DomainEntity):
    user: str
    chat_id: Ref[Chat] | None = None
    mood: Mood = Mood.CALM
    credit: Decimal = Decimal(0)
    since: date = date(2026, 12, 22)
    tags: list[str] = Field(default_factory=list)
    place: Place | None = None


class Typing(DomainEntity, retention=Retention(keep=timedelta(seconds=60))):
    chat_id: OwnedBy[Chat]
    user: str


class Pulse(DomainEntity, retention=Retention(keep=timedelta(seconds=1))):
    user: str


class Quick(DomainEntity, retention=Retention(keep=timedelta(seconds=1))):
    chat_id: OwnedBy[Chat]
    user: str


class Blink(DomainEntity, retention=Retention(keep=timedelta(milliseconds=300))):
    user: str


class Room(DomainEntity):
    chat_ids: Refs[Chat] = ()


def services(
    redis: RedisDatabase,
) -> tuple[RunService, EntityService[Chat], EntityService[Presence]]:
    main = MemoryDatabase()
    runs = RunService(main, MemoryRunOutputStore())
    return (
        runs,
        EntityService(Repository(Chat, main, runs)),
        EntityService(Repository(Presence, redis, runs)),
    )


@pytest.mark.asyncio
async def test_entities_are_written_read_and_deleted(redis: RedisDatabase) -> None:
    _, chats, presence = services(redis)
    chat = (await chats.create(Chat(title="ops"), USER)).item
    written = (
        await presence.create(
            Presence(
                user="ann",
                chat_id=chat.id,
                mood=Mood.BUSY,
                credit=Decimal("1.50"),
                tags=["a"],
                place=Place(room="7"),
            ),
            USER,
        )
    ).item

    assert await presence.get(written.id) == written
    updated = (await presence.update_fields(written.id, {"user": "bob"}, USER)).item
    assert await presence.get(written.id) == updated
    await presence.delete(written.id, USER)
    assert await presence.get(written.id) is None
    assert await presence.count() == 0


@pytest.mark.asyncio
async def test_find_by_indexes_and_by_scan(redis: RedisDatabase) -> None:
    _, chats, presence = services(redis)
    ops, dev = [(await chats.create(Chat(title=t), USER)).item for t in ("ops", "dev")]
    made = [
        (await presence.create(Presence(user=user, chat_id=chat.id), USER)).item
        for user, chat in (("ann", ops), ("bob", ops), ("eve", dev))
    ]

    assert await presence.find({"chat_id": ops.id}) == made[:2]
    assert await presence.find({"chat_id": AnyOf([dev.id])}) == made[2:]
    assert await presence.find({"user": "eve"}) == made[2:]
    assert await presence.find({"mood": Mood.CALM}, limit=1, offset=1) == made[1:2]
    assert await presence.count_by("chat_id") == {ops.id: 2, dev.id: 1}

    await presence.update_fields(made[0].id, {"chat_id": dev.id}, USER)

    assert await presence.find({"chat_id": ops.id}) == [made[1]]
    assert [p.user for p in await presence.find()] == ["ann", "bob", "eve"]


@pytest.mark.asyncio
async def test_a_list_of_references_is_found_by_has(redis: RedisDatabase) -> None:
    main = MemoryDatabase()
    runs = RunService(main, MemoryRunOutputStore())
    chats = EntityService(Repository(Chat, main, runs))
    rooms = EntityService(Repository(Room, redis, runs))
    chat = (await chats.create(Chat(title="ops"), USER)).item
    room = (await rooms.create(Room(chat_ids=(chat.id,)), USER)).item

    assert await rooms.find({"chat_ids": Has(chat.id)}) == [room]
    assert await rooms.find({"chat_ids": Has(uuid4())}) == []


@pytest.mark.asyncio
async def test_references_to_postgres_side_are_weak(redis: RedisDatabase) -> None:
    main = MemoryDatabase()
    runs = RunService(main, MemoryRunOutputStore())
    chats = EntityService(Repository(Chat, main, runs))
    typing = EntityService(Repository(Typing, redis, runs))
    chat = (await chats.create(Chat(title="ops"), USER)).item

    with pytest.raises(ReferenceViolation):
        await typing.create(Typing(chat_id=uuid4(), user="ann"), USER)
    await typing.create(Typing(chat_id=chat.id, user="ann"), USER)
    await chats.delete(chat.id, USER)

    assert await typing.count() == 0


@pytest.mark.asyncio
async def test_retention_is_a_redis_expiry(redis: RedisDatabase) -> None:
    main = MemoryDatabase()
    runs = RunService(main, MemoryRunOutputStore())
    pulses = EntityService(Repository(Pulse, redis, runs))
    pulse = (await pulses.create(Pulse(user="ann"), USER)).item

    assert 0 < await redis.client.pttl(redis.row_key("pulse", str(pulse.id))) <= 1000
    await asyncio.sleep(1.2)

    assert await pulses.get(pulse.id) is None
    assert await pulses.find() == []
    assert await redis.client.zcard(redis.rows_key("pulse")) == 0
    assert await RetentionLoop(runs).delete_expired() == 0  # Redis deletes them


@pytest.mark.asyncio
async def test_a_transaction_writes_all_or_nothing(redis: RedisDatabase) -> None:
    runs, _, presence = services(redis)
    seen: list[str] = []

    class SeePresence(EntityHandler[Presence, None], on_created=True):
        async def run(self, entity_snapshot: Presence, context: RunContext) -> None:
            seen.append(entity_snapshot.user)

    presence.register_handlers(background_handler=SeePresence())

    with pytest.raises(RuntimeError):
        async with presence.transaction():
            await presence.create(Presence(user="ann"), USER)
            assert await presence.count() == 1  # its own write
            raise RuntimeError
    async with presence.transaction():
        for user in ("bob", "eve"):
            await presence.create(Presence(user=user), USER)
    await runs.run_until_queue_empty()
    await runs.stop()

    assert [p.user for p in await presence.find()] == ["bob", "eve"]
    assert sorted(seen) == ["bob", "eve"]


@pytest.mark.asyncio
async def test_a_table_written_all_the_time_keeps_only_live_ids(
    redis: RedisDatabase,
) -> None:
    main = MemoryDatabase()
    runs = RunService(main, MemoryRunOutputStore())
    chats = EntityService(Repository(Chat, main, runs))
    typing = EntityService(Repository(Quick, redis, runs))
    chat = (await chats.create(Chat(title="ops"), USER)).item
    for user in ("ann", "bob"):
        await typing.create(Quick(chat_id=chat.id, user=user), USER)
    await asyncio.sleep(1.2)
    await typing.create(Quick(chat_id=chat.id, user="eve"), USER)

    index_key = redis.index_key(
        "quick", Column("chat_id", ColumnType.UUID), f'"{chat.id}"'
    )
    assert await redis.client.zcard(redis.rows_key("quick")) == 1
    assert await redis.client.zcard(index_key) == 1
    assert 0 < await redis.client.pttl(index_key) <= 1000


@pytest.mark.asyncio
async def test_concurrent_writes_leave_the_indexes_of_the_row_that_won(
    redis: RedisDatabase,
) -> None:
    _, chats, presence = services(redis)
    ops, dev, qa = [
        (await chats.create(Chat(title=t), USER)).item for t in ("ops", "dev", "qa")
    ]
    made = (await presence.create(Presence(user="ann", chat_id=ops.id), USER)).item

    await asyncio.gather(
        presence.update_fields(made.id, {"chat_id": dev.id}, USER),
        presence.update_fields(made.id, {"chat_id": qa.id}, USER),
    )

    stored = await presence.get(made.id)
    assert stored is not None
    assert await presence.count_by("chat_id") == {stored.chat_id: 1}
    for chat in (ops, dev, qa):
        expected = 1 if chat.id == stored.chat_id else 0
        assert await presence.count({"chat_id": chat.id}) == expected


@pytest.mark.asyncio
async def test_count_reads_the_index_not_the_rows(redis: RedisDatabase) -> None:
    _, chats, presence = services(redis)
    chat = (await chats.create(Chat(title="ops"), USER)).item
    for user in ("ann", "bob"):
        await presence.create(Presence(user=user, chat_id=chat.id), USER)
    await redis.client.delete(*[k async for k in redis.client.scan_iter("*:row:*")])

    assert await presence.count({"chat_id": chat.id}) == 2  # rows are not read
    assert await presence.count({"chat_id": AnyOf([chat.id, uuid4()])}) == 2
    assert await presence.count({"user": "ann"}) == 0  # a scan reads them


@pytest.mark.asyncio
async def test_a_retention_under_a_second_keeps_rows_found(
    redis: RedisDatabase,
) -> None:
    runs = RunService(MemoryDatabase(), MemoryRunOutputStore())
    blinks = EntityService(Repository(Blink, redis, runs))
    blink = (await blinks.create(Blink(user="ann"), USER)).item

    assert await blinks.find() == [blink]
    await asyncio.sleep(0.4)
    assert await blinks.find() == []
