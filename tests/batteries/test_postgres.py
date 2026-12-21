"""Run against a real Postgres: ``TEMPLUM_TEST_POSTGRES_DSN`` points at a
database whose user may create databases; each test gets a fresh one."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import asyncpg
import pytest
import pytest_asyncio
from pydantic import BaseModel, SecretStr

from templum import (
    Author,
    DomainEntity,
    EntityHandler,
    EntityService,
    Repository,
    RunContext,
    RunService,
    RunStatus,
    TransactionConflict,
)
from templum.batteries.postgres import (
    PostgresConfig,
    PostgresDatabase,
    PostgresRunOutputStore,
)

ADMIN_DSN = os.environ.get("TEMPLUM_TEST_POSTGRES_DSN")
pytestmark = pytest.mark.skipif(
    ADMIN_DSN is None, reason="TEMPLUM_TEST_POSTGRES_DSN is not set"
)
USER = Author(user_id="u-1")


@pytest_asyncio.fixture
async def database() -> AsyncIterator[PostgresDatabase]:
    assert ADMIN_DSN is not None
    name = f"templum_test_{uuid4().hex}"
    admin = await asyncpg.connect(ADMIN_DSN)
    await admin.execute(f'CREATE DATABASE "{name}"')
    base, _, _ = ADMIN_DSN.rpartition("/")
    database = PostgresDatabase(PostgresConfig(DSN=SecretStr(f"{base}/{name}")))
    await database.connect()
    yield database
    await database.close()
    await admin.execute(f'DROP DATABASE "{name}"')
    await admin.close()


def at(second: int, microsecond: int = 0) -> datetime:
    return datetime(2026, 12, 21, 10, 0, second, microsecond, tzinfo=UTC)


@pytest.mark.asyncio
async def test_rows_are_written_read_and_deleted(database: PostgresDatabase) -> None:
    row = {"id": "c-1", "number": "A-1", "author": {"run_id": None}}

    await database.insert("claim", row)
    await database.replace("claim", {**row, "number": "A-2"})

    assert await database.get("claim", "c-1") == {**row, "number": "A-2"}
    with pytest.raises(ValueError):
        await database.insert("claim", row)
    await database.delete("claim", "c-1")
    assert await database.get("claim", "c-1") is None


@pytest.mark.asyncio
async def test_find_matches_fields_as_python_does(database: PostgresDatabase) -> None:
    run_id = uuid4()
    rows = [
        {"id": "1", "status": "new", "tags": ["a", "b"], "author": {"run_id": None}},
        {"id": "2", "status": "new", "tags": ["a"], "author": {"run_id": run_id}},
        {"id": "3", "status": "sent", "tags": ["a"], "author": {"run_id": None}},
    ]
    for row in rows:
        await database.insert("claim", row)

    def ids(found: list[dict]) -> list[str]:
        return [row["id"] for row in found]

    assert ids(await database.find("claim", {"status": "new"})) == ["1", "2"]
    assert ids(await database.find("claim", {"author.run_id": None})) == ["1", "3"]
    assert ids(await database.find("claim", {"author.run_id": run_id})) == ["2"]
    assert ids(await database.find("claim", {"tags": ["a"]})) == ["2", "3"]
    assert ids(await database.find("claim", {"tags": "a"})) == []
    assert ids(await database.find("claim", limit=1, offset=1)) == ["2"]
    assert await database.find("missing_table") == []


@pytest.mark.asyncio
async def test_find_orders_moments_and_numbers(database: PostgresDatabase) -> None:
    moments = [at(1, 500_000), at(1), at(0, 999_999), at(2)]
    for index, moment in enumerate(moments):
        await database.insert(
            "claim", {"id": str(index), "created_at": moment, "amount": 10 - index * 3}
        )

    by_moment = await database.find("claim", order_by="created_at")
    by_amount = await database.find("claim", order_by="amount", descending=True)

    assert [row["id"] for row in by_moment] == ["2", "1", "0", "3"]
    assert [row["amount"] for row in by_amount] == [10, 7, 4, 1]


@pytest.mark.asyncio
async def test_transaction_rolls_back_and_calls_back_after_commit(
    database: PostgresDatabase,
) -> None:
    committed: list[str] = []

    with pytest.raises(RuntimeError):
        async with database.transaction() as transaction:
            await transaction.insert("claim", {"id": "c-1"})
            transaction.after_commit(lambda: committed.append("rolled back"))
            raise RuntimeError
    async with database.transaction() as transaction:
        await transaction.insert("claim", {"id": "c-2"})
        transaction.after_commit(lambda: committed.append("c-2"))

    assert await database.get("claim", "c-1") is None
    assert await database.get("claim", "c-2") is not None
    assert committed == ["c-2"]


@pytest.mark.asyncio
async def test_concurrent_read_then_write_raises_conflict(
    database: PostgresDatabase,
) -> None:
    await database.insert("counter", {"id": "c", "value": 0})
    both_read = asyncio.Barrier(2)

    async def increment() -> None:
        async with database.transaction() as transaction:
            row = await transaction.get("counter", "c")
            assert row is not None
            await both_read.wait()
            await transaction.replace("counter", {**row, "value": row["value"] + 1})

    results = await asyncio.gather(increment(), increment(), return_exceptions=True)

    assert sum(isinstance(result, TransactionConflict) for result in results) == 1
    assert await database.get("counter", "c") == {"id": "c", "value": 1}


class Claim(DomainEntity):
    number: str


class ClaimChecked(BaseModel):
    number: str


class CheckClaim(EntityHandler[Claim, ClaimChecked], on_created=True):
    async def run(self, entity_snapshot: Claim, context: RunContext) -> ClaimChecked:
        with context.progress.step("check", "Check the claim"):
            pass
        return ClaimChecked(number=entity_snapshot.number)


@pytest_asyncio.fixture
async def run_service(database: PostgresDatabase) -> AsyncIterator[RunService]:
    service = RunService(
        database,
        PostgresRunOutputStore(database, poll_interval=timedelta(milliseconds=10)),
        poll_interval=timedelta(milliseconds=10),
        output_flush_interval=timedelta(milliseconds=10),
    )
    yield service
    await service.stop()


@pytest.mark.asyncio
async def test_entities_and_runs_live_in_postgres(
    database: PostgresDatabase, run_service: RunService
) -> None:
    claims = EntityService(Repository(Claim, database, run_service))
    claims.register_handlers(background_handler=CheckClaim())

    written = await claims.create(Claim(number="A-1"), USER)
    await run_service.run_until_queue_empty()

    [queued] = written.runs
    run = await run_service.get(queued.id)
    assert run.status == RunStatus.DONE
    assert run.result == {"number": "A-1"}
    assert await claims.get(written.item.id) == written.item
    steps = await run_service.read_progress_steps(run.id, after=0)
    assert [step.status for step in steps.items] == ["running", "done"]


@pytest.mark.asyncio
async def test_output_read_waits_for_appended_items(
    database: PostgresDatabase,
) -> None:
    store = PostgresRunOutputStore(database, poll_interval=timedelta(milliseconds=10))
    run_id = UUID(int=1)

    async def append_later() -> None:
        await asyncio.sleep(0.05)
        await store.append_stream_chunks(run_id, [{"text": "hi"}])

    appending = asyncio.create_task(append_later())
    page = await store.read_stream_chunks(run_id, after=0, wait=timedelta(seconds=2))
    await appending

    assert page.items == [{"text": "hi"}]
    assert page.next == 1
    empty = await store.read_stream_chunks(run_id, after=1)
    assert empty.items == []


class CountExecutions(EntityHandler[Claim, None], on_created=True):
    def __init__(self, executed: list[UUID]) -> None:
        self.executed = executed

    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        await asyncio.sleep(0.01)
        self.executed.append(entity_snapshot.id)


@pytest.mark.asyncio
async def test_two_replicas_execute_every_run_once(
    database: PostgresDatabase,
) -> None:
    executed: list[UUID] = []
    replicas = [
        RunService(
            database,
            PostgresRunOutputStore(database),
            poll_interval=timedelta(milliseconds=10),
        )
        for _ in range(2)
    ]
    services = [EntityService(Repository(Claim, database, run)) for run in replicas]
    for service in services:
        service.register_handlers(background_handler=CountExecutions(executed))

    for number in range(20):
        await services[number % 2].create(Claim(number=str(number)), USER)
    await asyncio.gather(
        *(replica.run_until_queue_empty(concurrency=4) for replica in replicas)
    )
    for replica in replicas:
        await replica.stop()

    assert len(executed) == 20
    assert len(set(executed)) == 20
