"""The same contract for every store. Redis runs against a real server when
``TEMPLUM_TEST_REDIS_URL`` is set; each test gets an empty database."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import timedelta
from uuid import UUID

import pytest
import pytest_asyncio
from pydantic import BaseModel
from redis.asyncio import Redis

from templum import (
    Author,
    DomainEntity,
    EntityHandler,
    EntityService,
    MemoryDatabase,
    Repository,
    RunContext,
    RunService,
    RunStatus,
)
from templum.batteries.key_value import (
    BaseKeyValueStore,
    KeyValueRunOutputStore,
    MemoryKeyValueStore,
)
from templum.batteries.key_value.redis import RedisKeyValueStore

REDIS_URL = os.environ.get("TEMPLUM_TEST_REDIS_URL")


@pytest_asyncio.fixture(params=["memory", "redis"])
async def store(request: pytest.FixtureRequest) -> AsyncIterator[BaseKeyValueStore]:
    if request.param == "memory":
        yield MemoryKeyValueStore()
        return
    if REDIS_URL is None:
        pytest.skip("TEMPLUM_TEST_REDIS_URL is not set")
    client = Redis.from_url(REDIS_URL)
    await client.flushdb()
    yield RedisKeyValueStore(client)
    await client.flushdb()
    await client.aclose()


@pytest.mark.asyncio
async def test_values_are_set_read_and_deleted(store: BaseKeyValueStore) -> None:
    await store.set("greeting", b"hello")

    assert await store.get("greeting") == b"hello"
    await store.delete("greeting")
    await store.delete("greeting")
    assert await store.get("greeting") is None


@pytest.mark.asyncio
async def test_keys_expire(store: BaseKeyValueStore) -> None:
    await store.set("code", b"1234", ttl=timedelta(seconds=1))
    await store.append("log", [b"a"], ttl=timedelta(seconds=1))

    await asyncio.sleep(1.1)

    assert await store.get("code") is None
    assert await store.read_list("log") == []


@pytest.mark.asyncio
async def test_increment_counts_from_zero(store: BaseKeyValueStore) -> None:
    assert await store.increment("calls") == 1
    assert await store.increment("calls", 4) == 5
    assert await store.get("calls") == b"5"


@pytest.mark.asyncio
async def test_lists_append_and_read_from_a_position(
    store: BaseKeyValueStore,
) -> None:
    assert await store.append("log", [b"a", b"b"]) == 2
    assert await store.append("log", [b"c"]) == 3
    assert await store.append("log", []) == 3

    assert await store.read_list("log") == [b"a", b"b", b"c"]
    assert await store.read_list("log", 2) == [b"c"]
    assert await store.read_list("log", 5) == []
    assert await store.read_list("missing") == []


@pytest.mark.asyncio
async def test_key_read_the_other_way_raises_type_error(
    store: BaseKeyValueStore,
) -> None:
    await store.set("value", b"1")
    await store.append("list", [b"1"])

    with pytest.raises(TypeError):
        await store.read_list("value")
    with pytest.raises(TypeError):
        await store.append("value", [b"2"])
    with pytest.raises(TypeError):
        await store.get("list")


@pytest.mark.asyncio
async def test_run_output_read_waits_for_appended_items(
    store: BaseKeyValueStore,
) -> None:
    outputs = KeyValueRunOutputStore(store, poll_interval=timedelta(milliseconds=10))
    run_id = UUID(int=1)

    async def append_later() -> None:
        await asyncio.sleep(0.05)
        await outputs.append_stream_chunks(run_id, [{"text": "hi"}])

    appending = asyncio.create_task(append_later())
    page = await outputs.read_stream_chunks(run_id, after=0, wait=timedelta(seconds=2))
    await appending

    assert page.items == [{"text": "hi"}]
    assert page.next == 1
    assert (await outputs.read_stream_chunks(run_id, after=1)).items == []


class Claim(DomainEntity):
    number: str


class ClaimChecked(BaseModel):
    number: str


class CheckClaim(EntityHandler[Claim, ClaimChecked], on_created=True):
    async def run(self, entity_snapshot: Claim, context: RunContext) -> ClaimChecked:
        with context.progress.step("check", "Check the claim"):
            pass
        return ClaimChecked(number=entity_snapshot.number)


@pytest.mark.asyncio
async def test_run_service_keeps_progress_in_the_store(
    store: BaseKeyValueStore,
) -> None:
    database = MemoryDatabase()
    run_service = RunService(
        database,
        KeyValueRunOutputStore(store),
        poll_interval=timedelta(milliseconds=10),
        output_flush_interval=timedelta(milliseconds=10),
    )
    claims = EntityService(Repository(Claim, database, run_service))
    claims.register_handlers(background_handler=CheckClaim())

    written = await claims.create(Claim(number="A-1"), Author(user_id="u-1"))
    await run_service.run_until_queue_empty()
    await run_service.stop()

    [run] = written.runs
    assert (await run_service.get(run.id)).status == RunStatus.DONE
    steps = await run_service.read_progress_steps(run.id, after=0)
    assert [step.status for step in steps.items] == ["running", "done"]
