"""Run against a real Postgres: ``TEMPLUM_TEST_POSTGRES_DSN`` points at a
database whose user may create databases; each test gets a fresh one."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import pytest
import pytest_asyncio
from pydantic import BaseModel, Field, SecretStr

from templum import (
    AnyOf,
    Author,
    Before,
    DomainEntity,
    EntityHandler,
    EntityService,
    Has,
    OwnedBy,
    Ref,
    ReferenceViolation,
    Refs,
    Repository,
    Retention,
    RetentionLoop,
    RunContext,
    RunService,
    RunStatus,
    TransactionConflict,
)
from templum.batteries.postgres import (
    PostgresConfig,
    PostgresDatabase,
    PostgresRunOutputStore,
    sqlalchemy_metadata,
)
from templum.runtime.storage.base import Column, ColumnType, TableSchema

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


CLAIMS = TableSchema(
    columns=(
        Column("id", ColumnType.TEXT),
        Column("number", ColumnType.TEXT, nullable=True),
        Column("status", ColumnType.TEXT, nullable=True),
        Column("tags", ColumnType.TEXT, nullable=True, array=True),
        Column("amount", ColumnType.INTEGER, nullable=True),
        Column("created_at", ColumnType.TIMESTAMP, nullable=True),
        Column("author", ColumnType.JSON, nullable=True),
    ),
    indexes=(("status",), ("tags",), ("author",)),
)
COUNTERS = TableSchema(
    columns=(Column("id", ColumnType.TEXT), Column("value", ColumnType.INTEGER))
)


def claim(row_id: str, **fields: Any) -> dict[str, Any]:
    columns = (column.name for column in CLAIMS.columns)
    return {name: None for name in columns} | {"id": row_id} | fields


@pytest_asyncio.fixture
async def claims(database: PostgresDatabase) -> PostgresDatabase:
    database.declare("claim", CLAIMS)
    database.declare("counter", COUNTERS)
    await database.create_tables()
    return database


@pytest.mark.asyncio
async def test_rows_are_written_read_and_deleted(claims: PostgresDatabase) -> None:
    row = claim("c-1", number="A-1", author={"run_id": None})

    await claims.insert("claim", row)
    await claims.replace("claim", {**row, "number": "A-2"})

    assert await claims.get("claim", "c-1") == {**row, "number": "A-2"}
    with pytest.raises(ValueError):
        await claims.insert("claim", row)
    await claims.delete("claim", "c-1")
    assert await claims.get("claim", "c-1") is None


@pytest.mark.asyncio
async def test_the_engine_never_creates_tables(database: PostgresDatabase) -> None:
    database.declare("claim", CLAIMS)

    with pytest.raises(asyncpg.UndefinedTableError):
        await database.insert("claim", claim("c-1"))


def test_metadata_refuses_a_reference_to_an_entity_left_out() -> None:
    with pytest.raises(ValueError, match="Bill.payer_id refers to payer"):
        sqlalchemy_metadata([Bill])
    metadata = sqlalchemy_metadata([Bill], in_other_databases=[Payer])

    assert not metadata.tables["bill"].foreign_keys


def test_metadata_for_migrations_holds_entities_and_runs() -> None:
    metadata = sqlalchemy_metadata([Payer, Bill, Line])

    assert set(metadata.tables) == {
        "payer",
        "bill",
        "line",
        "runs",
        "entity_handler_states",
        "run_progress_steps",
        "run_stream_chunks",
    }
    bill = metadata.tables["bill"]
    [key] = bill.foreign_key_constraints
    assert (key.name, key.ondelete, key.deferrable) == (
        "bill_payer_id_fk",
        "NO ACTION",
        True,
    )
    assert {index.name for index in bill.indexes} == {
        "bill_created_at",
        "bill_payer_id",
    }
    assert not bill.c.payer_id.nullable


@pytest.mark.asyncio
async def test_a_table_is_used_only_once_declared(database: PostgresDatabase) -> None:
    with pytest.raises(ValueError, match="not declared"):
        await database.find("missing_table")
    database.declare("claim", CLAIMS)
    with pytest.raises(ValueError, match="no columns extra"):
        await database.insert("claim", claim("c-1", extra=1))


@pytest.mark.asyncio
async def test_find_matches_fields_as_python_does(claims: PostgresDatabase) -> None:
    run_id = uuid4()
    rows = [
        claim("1", status="new", tags=["a", "b"], author={"run_id": None}),
        claim("2", status="new", tags=["a"], author={"run_id": run_id}),
        claim("3", status="sent", tags=["a"], author={"run_id": None}),
    ]
    for row in rows:
        await claims.insert("claim", row)

    def ids(found: list[dict]) -> list[str]:
        return [row["id"] for row in found]

    assert ids(await claims.find("claim", {"status": "new"})) == ["1", "2"]
    assert ids(await claims.find("claim", {"status": AnyOf(["sent"])})) == ["3"]
    assert ids(await claims.find("claim", {"number": None})) == ["1", "2", "3"]
    assert ids(await claims.find("claim", {"author.run_id": None})) == ["1", "3"]
    assert ids(await claims.find("claim", {"author.run_id": run_id})) == ["2"]
    assert ids(await claims.find("claim", {"tags": ["a"]})) == ["2", "3"]
    assert ids(await claims.find("claim", {"tags": Has("b")})) == ["1"]
    assert ids(await claims.find("claim", limit=1, offset=1)) == ["2"]
    assert await claims.count_by("claim", "author.run_id") == {None: 2, str(run_id): 1}


@pytest.mark.asyncio
async def test_find_orders_moments_and_numbers(claims: PostgresDatabase) -> None:
    moments = [at(1, 500_000), at(1), at(0, 999_999), at(2)]
    for index, moment in enumerate(moments):
        await claims.insert(
            "claim", claim(str(index), created_at=moment, amount=10 - index * 3)
        )

    by_moment = await claims.find("claim", order_by="created_at")
    by_amount = await claims.find("claim", order_by="amount", descending=True)

    assert [row["id"] for row in by_moment] == ["2", "1", "0", "3"]
    assert [row["amount"] for row in by_amount] == [10, 7, 4, 1]


@pytest.mark.asyncio
async def test_transaction_rolls_back_and_calls_back_after_commit(
    claims: PostgresDatabase,
) -> None:
    committed: list[str] = []

    with pytest.raises(RuntimeError):
        async with claims.transaction() as transaction:
            await transaction.insert("claim", claim("c-1"))
            transaction.after_commit(lambda: committed.append("rolled back"))
            raise RuntimeError
    async with claims.transaction() as transaction:
        await transaction.insert("claim", claim("c-2"))
        transaction.after_commit(lambda: committed.append("c-2"))

    assert await claims.get("claim", "c-1") is None
    assert await claims.get("claim", "c-2") is not None
    assert committed == ["c-2"]


@pytest.mark.asyncio
async def test_concurrent_read_then_write_raises_conflict(
    claims: PostgresDatabase,
) -> None:
    await claims.insert("counter", {"id": "c", "value": 0})
    both_read = asyncio.Barrier(2)

    async def increment() -> None:
        async with claims.transaction() as transaction:
            row = await transaction.get("counter", "c")
            assert row is not None
            await both_read.wait()
            await transaction.replace("counter", {**row, "value": row["value"] + 1})

    results = await asyncio.gather(increment(), increment(), return_exceptions=True)

    assert sum(isinstance(result, TransactionConflict) for result in results) == 1
    assert await claims.get("counter", "c") == {"id": "c", "value": 1}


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
    await database.create_tables()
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
    await database.create_tables()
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
    await database.create_tables()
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


class Priority(StrEnum):
    LOW = "low"
    HIGH = "high"


class Address(BaseModel):
    city: str


class Invoice(DomainEntity):
    number: str
    amount: Decimal
    due: date
    paid: bool = False
    priority: Priority = Priority.LOW
    tags: list[str] = Field(default_factory=list)
    payer_id: UUID | None = None
    billed_to: Address
    extra: dict[str, Any] = Field(default_factory=dict)


@pytest.mark.asyncio
async def test_fields_are_columns_of_their_types(database: PostgresDatabase) -> None:
    runs = RunService(database, PostgresRunOutputStore(database))
    invoices = EntityService(Repository(Invoice, database, runs))
    await database.create_tables()
    invoice = Invoice(
        number="I-1",
        amount=Decimal("10.50"),
        due=date(2026, 12, 31),
        priority=Priority.HIGH,
        tags=["urgent"],
        billed_to=Address(city="Oslo"),
        extra={"note": "x"},
    )

    written = (await invoices.create(invoice, USER)).item

    async with database.pool.acquire() as connection:
        types = dict(
            await connection.fetch(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_name = 'invoice'"
            )
        )
        not_null = await connection.fetchval(
            "SELECT is_nullable FROM information_schema.columns "
            "WHERE table_name = 'invoice' AND column_name = 'number'"
        )
    assert types == {
        "id": "uuid",
        "created_at": "timestamp with time zone",
        "updated_at": "timestamp with time zone",
        "created_by": "jsonb",
        "updated_by": "jsonb",
        "number": "text",
        "amount": "numeric",
        "due": "date",
        "paid": "boolean",
        "priority": "text",
        "tags": "ARRAY",
        "payer_id": "uuid",
        "billed_to": "jsonb",
        "extra": "jsonb",
    }
    assert not_null == "NO"
    assert await invoices.get(written.id) == written
    assert await invoices.count({"priority": Priority.HIGH, "tags": Has("urgent")}) == 1
    assert await invoices.count({"billed_to.city": "Oslo", "payer_id": None}) == 1


class Payer(DomainEntity):
    name: str


class Bill(DomainEntity):
    payer_id: Ref[Payer]
    status: str = "new"


class Line(DomainEntity):
    bill_id: OwnedBy[Bill]
    amount: int


class Batch(DomainEntity):
    bill_ids: Refs[Bill] = ()


def _services(
    database: PostgresDatabase,
) -> tuple[
    EntityService[Payer], EntityService[Bill], EntityService[Line], EntityService[Batch]
]:
    runs = RunService(database, PostgresRunOutputStore(database))
    return (
        EntityService(Repository(Payer, database, runs)),
        EntityService(Repository(Bill, database, runs)),
        EntityService(Repository(Line, database, runs)),
        EntityService(Repository(Batch, database, runs)),
    )


@pytest.mark.asyncio
async def test_a_reference_is_a_column_with_an_index_and_a_foreign_key(
    database: PostgresDatabase,
) -> None:
    payers, bills, _, _ = _services(database)
    await database.create_tables()
    payer = (await payers.create(Payer(name="Acme"), USER)).item
    await bills.create(Bill(payer_id=payer.id), USER)

    async with database.pool.acquire() as connection:
        column = await connection.fetchval("SELECT payer_id FROM bill LIMIT 1")
        index = await connection.fetchval(
            "SELECT true FROM pg_indexes WHERE indexname = 'bill_payer_id'"
        )
        key = await connection.fetchval(
            "SELECT confdeltype FROM pg_constraint WHERE conname = 'bill_payer_id_fk'"
        )
    assert column == payer.id and index
    assert key == b"a"  # no action: a payer named by a bill is not deleted


@pytest.mark.asyncio
async def test_references_are_enforced_at_commit(database: PostgresDatabase) -> None:
    payers, bills, lines, _ = _services(database)
    await database.create_tables()

    with pytest.raises(ReferenceViolation):
        await bills.create(Bill(payer_id=uuid4()), USER)
    payer = Payer(name="Acme")
    async with bills.transaction():
        bill = (await bills.create(Bill(payer_id=payer.id), USER)).item
        await payers.create(payer, USER)
    for amount in (10, 20):
        await lines.create(Line(bill_id=bill.id, amount=amount), USER)
    with pytest.raises(ReferenceViolation):
        await payers.delete(payer.id, USER)
    await bills.delete(bill.id, USER)

    assert await payers.get(payer.id) is not None
    assert await lines.count() == 0


@pytest.mark.asyncio
async def test_counts_and_matches_run_in_postgres(database: PostgresDatabase) -> None:
    payers, bills, _, batches = _services(database)
    await database.create_tables()
    payer = (await payers.create(Payer(name="Acme"), USER)).item
    made = [
        (await bills.create(Bill(payer_id=payer.id, status=status), USER)).item
        for status in ("new", "new", "paid")
    ]
    await batches.create(Batch(bill_ids=(made[0].id, made[2].id)), USER)

    assert await bills.count() == 3
    assert await bills.count_by("status") == {"new": 2, "paid": 1}
    assert await bills.count_by("payer_id", {"status": "new"}) == {payer.id: 2}
    found = await bills.find({"id": AnyOf([made[0].id, made[2].id])})
    assert {b.id for b in found} == {made[0].id, made[2].id}
    assert await batches.count({"bill_ids": Has(made[2].id)}) == 1
    assert await batches.count({"bill_ids": Has(made[1].id)}) == 0


class Visit(
    DomainEntity,
    retention=Retention(keep=timedelta(0), where={"status": "closed"}),
):
    status: str = "closed"


class VisitNote(DomainEntity):
    visit_id: OwnedBy[Visit]


class NoteVisit(EntityHandler[Visit, None], on_created=True):
    async def run(self, entity_snapshot: Visit, context: RunContext) -> None:
        with context.progress.step("note", "Note the visit"):
            pass


@pytest.mark.asyncio
async def test_retention_deletes_in_postgres(database: PostgresDatabase) -> None:
    output = PostgresRunOutputStore(database)
    runs = RunService(database, output)
    visits = EntityService(Repository(Visit, database, runs))
    notes = EntityService(Repository(VisitNote, database, runs))
    visits.register_handlers(background_handler=NoteVisit())
    await database.create_tables()
    closed = await visits.create(Visit(), USER)
    kept = (await visits.create(Visit(status="open"), USER)).item
    await notes.create(VisitNote(visit_id=closed.item.id), USER)
    await runs.run_until_queue_empty()
    await runs.stop()

    assert await visits.find({"created_at": Before(at(0))}) == []
    loop = RetentionLoop(runs, keep_finished_runs=timedelta(0))
    assert await loop.delete_expired() == 1 + 2  # one visit, two finished runs

    assert await visits.find() == [kept]
    assert await notes.count() == 0
    assert await runs.get_processing("visit", closed.item.id) == (
        await runs.get_processing("visit", uuid4())
    )
    [run] = closed.runs
    assert (await output.read_progress_steps(run.id, after=0)).items == []
