import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from uuid import UUID

import pytest
import pytest_asyncio
from pydantic import BaseModel

from templum import (
    Author,
    DomainEntity,
    EntityBusy,
    EntityHandler,
    MemoryDatabase,
    MemoryRunOutputStore,
    ProcessingStatus,
    Repository,
    Run,
    RunContext,
    RunService,
    RunSkipped,
    RunStatus,
    StreamingEntityHandler,
    SystemEntity,
    TransactionalEntityHandler,
    WriteOperation,
    WriteOptions,
    WriteRejected,
)
from templum.runtime.clock import utc_now

USER = Author(user_id="u-1")
FAR_FUTURE = timedelta(days=1)


class Claim(DomainEntity):
    number: str
    status: str = "new"
    amount: int = 0


class Note(DomainEntity):
    claim_id: UUID
    text: str


class ClaimChecked(BaseModel):
    number: str


@pytest.fixture
def database() -> MemoryDatabase:
    return MemoryDatabase()


@pytest.fixture
def output_store() -> MemoryRunOutputStore:
    return MemoryRunOutputStore()


@pytest_asyncio.fixture
async def run_service(
    database: MemoryDatabase, output_store: MemoryRunOutputStore
) -> AsyncIterator[RunService]:
    service = RunService(
        database,
        output_store,
        lease_duration=timedelta(seconds=5),
        poll_interval=timedelta(milliseconds=10),
        output_flush_interval=timedelta(milliseconds=10),
    )
    yield service
    await service.stop()


@pytest.fixture
def claims(database: MemoryDatabase, run_service: RunService) -> Repository[Claim]:
    return Repository(Claim, database, run_service)


@pytest.fixture
def notes(database: MemoryDatabase, run_service: RunService) -> Repository[Note]:
    return Repository(Note, database, run_service)


async def wait_until(condition: Callable[[], Awaitable[bool]]) -> None:
    async with asyncio.timeout(2):
        while not await condition():
            await asyncio.sleep(0.005)


async def run_status_is(
    run_service: RunService, run_id: UUID, *statuses: RunStatus
) -> bool:
    return (await run_service.get(run_id)).status in statuses


class CheckClaim(EntityHandler[Claim, ClaimChecked], on_created=True):
    def __init__(self, claims: Repository[Claim]) -> None:
        self.claims = claims

    async def run(self, entity_snapshot: Claim, context: RunContext) -> ClaimChecked:
        with context.progress.step("check", "Check the claim"):
            claim = await self.claims.get(entity_snapshot.id)
            assert claim is not None
            await self.claims.update(
                claim.model_copy(update={"status": "checked"}), context.author
            )
        return ClaimChecked(number=entity_snapshot.number)


@pytest.mark.asyncio
async def test_write_queues_run_that_executes_after_commit(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    run_service.register_handlers([CheckClaim(claims)])

    written = await claims.create(Claim(number="c-1"), USER)
    [run] = written.runs
    assert run.status == RunStatus.QUEUED
    assert run.author == USER

    await run_service.run_until_queue_empty()

    run = await run_service.get(run.id)
    claim = await claims.get(written.item.id)
    assert run.status == RunStatus.DONE
    assert run.result == {"number": "c-1"}
    assert claim is not None and claim.status == "checked"
    assert claim.updated_by == Author.of_run(run.id, "CheckClaim")
    processing = await run_service.get_processing("claim", written.item.id)
    assert processing.status == ProcessingStatus.DONE
    steps = await run_service.read_progress_steps(run.id, after=0)
    assert [step.status for step in steps.items] == ["running", "done"]


class CountUpdates(EntityHandler[Claim, None], on_updated=True):
    def __init__(self, claims: Repository[Claim]) -> None:
        self.claims = claims

    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        bumped = entity_snapshot.model_copy(
            update={"amount": entity_snapshot.amount + 1}
        )
        await self.claims.update(bumped, context.author)


@pytest.mark.asyncio
async def test_handler_write_does_not_start_the_same_handler(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    run_service.register_handlers([CountUpdates(claims)])
    claim = (await claims.create(Claim(number="c-1"), USER)).item

    await claims.update(claim.model_copy(update={"status": "sent"}), USER)
    await run_service.run_until_queue_empty()

    runs = await run_service.find_runs(entity_id=claim.id)
    stored = await claims.get(claim.id)
    assert [run.status for run in runs] == [RunStatus.DONE]
    assert stored is not None and stored.amount == 1


class WatchStatus(EntityHandler[Claim, None], on_updated=(Claim.status,)):
    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        return None


@pytest.mark.asyncio
async def test_update_starts_only_handlers_of_changed_fields(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    run_service.register_handlers([WatchStatus()])
    claim = (await claims.create(Claim(number="c-1"), USER)).item

    amount_changed = await claims.update(claim.model_copy(update={"amount": 5}), USER)
    status_changed = await claims.update(
        amount_changed.item.model_copy(update={"status": "sent"}), USER
    )

    assert amount_changed.runs == []
    assert [run.changed_fields for run in status_changed.runs] == [["status"]]


@pytest.mark.asyncio
async def test_origin_of_a_run_is_the_write_that_started_its_tree(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    run_service.register_handlers([CheckClaim(claims), WatchStatus()])
    [check] = (await claims.create(Claim(number="c-1"), USER)).runs
    await run_service.run_until_queue_empty()

    [_, watch] = await run_service.get_tree(check.id)

    assert watch.author.run_id == check.id
    assert await run_service.get_origin(watch) == USER
    assert await run_service.get_origin(check) == USER


class WriteSeen(BaseModel):
    operation: WriteOperation
    changed_fields: list[str]


class SeeWrite(
    EntityHandler[Claim, WriteSeen], on_created=True, on_updated=True, on_deleted=True
):
    async def run(self, entity_snapshot: Claim, context: RunContext) -> WriteSeen:
        return WriteSeen(
            operation=context.operation, changed_fields=context.changed_fields
        )


@pytest.mark.asyncio
async def test_context_tells_the_write_the_run_reacts_to(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    run_service.register_handlers([SeeWrite()])
    claim = (await claims.create(Claim(number="c-1"), USER)).item
    await claims.update(claim.model_copy(update={"status": "sent"}), USER)
    await claims.delete(claim.id, USER)
    await run_service.run_until_queue_empty()

    runs = await run_service.find_runs(entity_id=claim.id)
    seen = {run.operation: run.result for run in runs}
    assert seen == {
        WriteOperation.CREATED: {"operation": "created", "changed_fields": []},
        WriteOperation.UPDATED: {"operation": "updated", "changed_fields": ["status"]},
        WriteOperation.DELETED: {"operation": "deleted", "changed_fields": []},
    }


class RejectNegativeAmount(TransactionalEntityHandler[Claim, None], on_created=True):
    def __init__(self, notes: Repository[Note]) -> None:
        self.notes = notes

    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        await self.notes.create(
            Note(claim_id=entity_snapshot.id, text="checked"), context.author
        )
        if entity_snapshot.amount < 0:
            raise WriteRejected("amount must not be negative")


@pytest.mark.asyncio
async def test_transactional_handler_rejects_the_whole_write(
    run_service: RunService, claims: Repository[Claim], notes: Repository[Note]
) -> None:
    run_service.register_handlers([RejectNegativeAmount(notes)])

    with pytest.raises(WriteRejected):
        await claims.create(Claim(number="c-1", amount=-1), USER)

    assert await claims.find() == []
    assert await notes.find() == []
    assert await run_service.find_runs() == []


@pytest.mark.asyncio
async def test_transactional_handler_run_is_stored_done_with_the_write(
    run_service: RunService, claims: Repository[Claim], notes: Repository[Note]
) -> None:
    run_service.register_handlers([RejectNegativeAmount(notes)])

    written = await claims.create(Claim(number="c-1", amount=1), USER)

    assert [run.status for run in written.runs] == [RunStatus.DONE]
    assert [note.text for note in await notes.find()] == ["checked"]


class WaitForRelease(EntityHandler[Claim, None], on_created=True):
    def __init__(self, claims: Repository[Claim]) -> None:
        self.claims = claims
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        self.started.set()
        await self.release.wait()
        await self.claims.update(
            entity_snapshot.model_copy(update={"status": "checked"}), context.author
        )


@pytest.mark.asyncio
async def test_users_cannot_change_an_entity_while_a_handler_runs_on_it(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    handler = WaitForRelease(claims)
    run_service.register_handlers([handler])
    claim = (await claims.create(Claim(number="c-1"), USER)).item
    await run_service.start(concurrency=2)
    await handler.started.wait()

    with pytest.raises(EntityBusy):
        await claims.update(claim.model_copy(update={"amount": 3}), USER)
    handler.release.set()
    await run_service.run_until_queue_empty()
    stored = await claims.get(claim.id)
    assert stored is not None
    await claims.update(stored.model_copy(update={"amount": 3}), USER)


@pytest.mark.asyncio
async def test_delayed_run_waits_and_late_run_expires(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    run_service.register_handlers([WatchStatus()])
    claim = (await claims.create(Claim(number="c-1"), USER)).item
    delayed = await claims.update(
        claim.model_copy(update={"status": "a"}),
        USER,
        WriteOptions(delay=timedelta(milliseconds=100)),
    )
    late = await claims.update(
        delayed.item.model_copy(update={"status": "b"}),
        USER,
        WriteOptions(delay=timedelta(seconds=1), expires_in=timedelta(milliseconds=50)),
    )

    await run_service.run_until_queue_empty()
    assert await run_status_is(run_service, delayed.runs[0].id, RunStatus.QUEUED)

    await wait_until(
        lambda: run_status_is(run_service, delayed.runs[0].id, RunStatus.DONE)
    )
    await wait_until(
        lambda: run_status_is(run_service, late.runs[0].id, RunStatus.EXPIRED)
    )


class SleepForever(
    EntityHandler[Claim, None],
    on_created=True,
    on_updated=True,
    cancel_previous_runs=True,
):
    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        await context.sleep_until(utc_now() + FAR_FUTURE)


async def is_sleeping(run_service: RunService, run_id: UUID) -> bool:
    return (await run_service.get(run_id)).sleeping_until is not None


@pytest.mark.asyncio
async def test_sleeping_run_frees_entity_and_wakes_on_cancel(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    run_service.register_handlers([SleepForever()])
    written = await claims.create(Claim(number="c-1"), USER)
    [run] = written.runs
    await run_service.start(concurrency=1)
    await wait_until(lambda: is_sleeping(run_service, run.id))

    await run_service.cancel(run.id, USER)

    await wait_until(lambda: run_status_is(run_service, run.id, RunStatus.CANCELLED))
    cancelled = await run_service.get(run.id)
    assert cancelled.cancel_requested_by == USER


@pytest.mark.asyncio
async def test_new_write_cancels_previous_runs_of_the_handler(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    run_service.register_handlers([SleepForever()])
    created = await claims.create(Claim(number="c-1"), USER)
    await run_service.start(concurrency=1)
    await wait_until(lambda: is_sleeping(run_service, created.runs[0].id))

    updated = await claims.update(created.item.model_copy(update={"amount": 1}), USER)

    await wait_until(lambda: is_sleeping(run_service, updated.runs[0].id))
    assert await run_status_is(run_service, created.runs[0].id, RunStatus.CANCELLED)


class TrackConcurrency(EntityHandler[Claim, None], on_created=True, on_updated=True):
    def __init__(self) -> None:
        self.active = 0
        self.most_active = 0
        self.seen_amounts: list[int] = []

    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        self.active += 1
        self.most_active = max(self.most_active, self.active)
        await asyncio.sleep(0.02)
        self.seen_amounts.append(entity_snapshot.amount)
        self.active -= 1


class LimitedTrackConcurrency(TrackConcurrency, on_created=True, max_concurrent_runs=1):
    pass


@pytest.mark.asyncio
async def test_runs_of_one_handler_for_one_entity_go_in_order(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    handler = TrackConcurrency()
    run_service.register_handlers([handler])
    claim = (await claims.create(Claim(number="c-1"), USER)).item
    for amount in (1, 2):
        claim = (
            await claims.update(claim.model_copy(update={"amount": amount}), USER)
        ).item

    await run_service.run_until_queue_empty()

    assert handler.seen_amounts == [0, 1, 2]
    assert handler.most_active == 1


@pytest.mark.asyncio
async def test_max_concurrent_runs_limits_the_handler(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    handler = LimitedTrackConcurrency()
    run_service.register_handlers([handler])
    for number in ("c-1", "c-2", "c-3"):
        await claims.create(Claim(number=number), USER)

    await run_service.run_until_queue_empty()

    assert len(handler.seen_amounts) == 3
    assert handler.most_active == 1


class SkipUnlessSent(EntityHandler[Claim, None], on_created=True):
    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        if entity_snapshot.status != "sent":
            raise RunSkipped("the claim is not sent")


class FailOnce(EntityHandler[Claim, None], on_created=True):
    def __init__(self) -> None:
        self.calls = 0

    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("payer portal is down")


@pytest.mark.asyncio
async def test_skipped_and_failed_runs_and_retry(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    run_service.register_handlers([SkipUnlessSent(), FailOnce()])
    written = await claims.create(Claim(number="c-1"), USER)
    await run_service.run_until_queue_empty()
    runs = {run.handler_class: await run_service.get(run.id) for run in written.runs}

    assert runs["SkipUnlessSent"].status == RunStatus.SKIPPED
    assert runs["SkipUnlessSent"].error == "the claim is not sent"
    assert runs["FailOnce"].status == RunStatus.FAILED
    assert runs["FailOnce"].error == "RuntimeError: payer portal is down"
    processing = await run_service.get_processing("claim", written.item.id)
    assert processing.status == ProcessingStatus.FAILED

    await run_service.retry(runs["FailOnce"].id)
    await run_service.run_until_queue_empty()

    assert await run_status_is(run_service, runs["FailOnce"].id, RunStatus.DONE)


@pytest.mark.asyncio
async def test_snapshot_that_no_longer_parses_fails_the_run(
    run_service: RunService, claims: Repository[Claim], database: MemoryDatabase
) -> None:
    run_service.register_handlers([WatchStatus()])
    claim = (await claims.create(Claim(number="c-1"), USER)).item
    [run] = (
        await claims.update(claim.model_copy(update={"status": "sent"}), USER)
    ).runs
    row = await database.get("runs", str(run.id))
    assert row is not None
    del row["entity_snapshot"]["number"]
    await database.replace("runs", row)

    await run_service.run_until_queue_empty()

    failed = await run_service.get(run.id)
    assert failed.status == RunStatus.FAILED
    assert failed.error is not None
    assert failed.error.startswith("the entity snapshot no longer matches Claim")


class RequeuedSleepForever(
    SleepForever, on_created=True, requeue_when_interrupted=True
):
    pass


async def mark_taken_by_dead_replica(database: MemoryDatabase, run: Run) -> None:
    taken = run.model_copy(
        update={"status": RunStatus.RUNNING, "lease_until": utc_now() - FAR_FUTURE}
    )
    await database.replace("runs", {**taken.model_dump(), "id": str(run.id)})


@pytest.mark.asyncio
async def test_run_of_dead_replica_fails_as_interrupted(
    run_service: RunService, claims: Repository[Claim], database: MemoryDatabase
) -> None:
    run_service.register_handlers([CheckClaim(claims)])
    [run] = (await claims.create(Claim(number="c-1"), USER)).runs
    await mark_taken_by_dead_replica(database, run)

    await run_service.run_until_queue_empty()

    interrupted = await run_service.get(run.id)
    assert interrupted.status == RunStatus.FAILED
    assert interrupted.error is not None and interrupted.error.startswith("interrupted")


@pytest.mark.asyncio
async def test_run_of_dead_replica_is_requeued_when_handler_asks(
    run_service: RunService, claims: Repository[Claim], database: MemoryDatabase
) -> None:
    run_service.register_handlers([RequeuedSleepForever()])
    [run] = (await claims.create(Claim(number="c-1"), USER)).runs
    await mark_taken_by_dead_replica(database, run)

    await run_service.run_until_queue_empty()

    assert await is_sleeping(run_service, run.id)


@pytest.mark.asyncio
async def test_stop_interrupts_sleeping_runs(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    run_service.register_handlers([RequeuedSleepForever()])
    [run] = (await claims.create(Claim(number="c-1"), USER)).runs
    await run_service.run_until_queue_empty()

    await run_service.stop()

    assert await run_status_is(run_service, run.id, RunStatus.QUEUED)


class AddNote(EntityHandler[Claim, None], on_created=True):
    def __init__(self, notes: Repository[Note]) -> None:
        self.notes = notes

    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        await self.notes.create(
            Note(claim_id=entity_snapshot.id, text="new"), context.author
        )


class NoteLine(BaseModel):
    text: str


class StreamNote(StreamingEntityHandler[Note, NoteLine], on_created=True):
    async def run(
        self, entity_snapshot: Note, context: RunContext
    ) -> AsyncIterator[NoteLine]:
        for word in ("first", "second"):
            yield NoteLine(text=word)


@pytest.mark.asyncio
async def test_run_tree_and_stream_chunks(
    run_service: RunService, claims: Repository[Claim], notes: Repository[Note]
) -> None:
    run_service.register_handlers([AddNote(notes), StreamNote()])
    [run] = (await claims.create(Claim(number="c-1"), USER)).runs

    await run_service.run_until_queue_empty()

    root, child = await run_service.get_tree(run.id)
    assert (root.handler_class, child.handler_class) == ("AddNote", "StreamNote")
    chunks = await run_service.read_stream_chunks(child.id, after=0)
    assert chunks.items == [{"text": "first"}, {"text": "second"}]
    assert chunks.next == 2


class AuditLogEntry(SystemEntity):
    text: str


class ReactToAudit(EntityHandler[AuditLogEntry, None], on_created=True):
    async def run(self, entity_snapshot: AuditLogEntry, context: RunContext) -> None:
        return None


def test_system_entity_without_opt_in_refuses_handlers(run_service: RunService) -> None:
    with pytest.raises(TypeError):
        run_service.register_handlers([ReactToAudit()])


class PollTwice(EntityHandler[Claim, None], on_created=True):
    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        for _ in range(2):
            await context.sleep_until(utc_now() + timedelta(milliseconds=20))


@pytest.mark.asyncio
async def test_run_until_queue_empty_waits_for_short_sleeps_only(
    run_service: RunService, claims: Repository[Claim]
) -> None:
    run_service.register_handlers([PollTwice(), SleepForever()])
    written = await claims.create(Claim(number="c-1"), USER)

    await run_service.run_until_queue_empty()

    runs = {run.handler_class: await run_service.get(run.id) for run in written.runs}
    assert runs["PollTwice"].status == RunStatus.DONE
    assert runs["SleepForever"].status == RunStatus.RUNNING
    assert runs["SleepForever"].sleeping_until is not None
