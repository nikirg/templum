import asyncio
from datetime import datetime, timedelta
from uuid import UUID

import pytest

from templum import (
    Author,
    Before,
    DomainEntity,
    EntityHandler,
    EntityService,
    MemoryDatabase,
    MemoryRunOutputStore,
    OwnedBy,
    Repository,
    Retention,
    RetentionLoop,
    RunContext,
    RunService,
    RunStatus,
)
from templum.runtime.clock import utc_now

USER = Author(user_id="u-1")


class Session(
    DomainEntity,
    retention=Retention(keep=timedelta(0), by="expires_at", where={"status": "closed"}),
):
    expires_at: datetime
    status: str = "closed"


class Note(DomainEntity):
    session_id: OwnedBy[Session]


class Upload(DomainEntity, retention=Retention(keep=timedelta(0), run_handlers=True)):
    name: str


def services(
    run_service: RunService | None = None,
) -> tuple[RunService, EntityService[Session], EntityService[Note]]:
    database = MemoryDatabase()
    runs = run_service or RunService(database, MemoryRunOutputStore())
    return (
        runs,
        EntityService(Repository(Session, database, runs)),
        EntityService(Repository(Note, database, runs)),
    )


def ago(seconds: int) -> datetime:
    return utc_now() - timedelta(seconds=seconds)


@pytest.mark.asyncio
async def test_expired_entities_go_quietly_with_what_they_own() -> None:
    runs, sessions, notes = services()
    deleted: list[UUID] = []

    class SeeDelete(EntityHandler[Session, None], on_deleted=True):
        async def run(self, entity_snapshot: Session, context: RunContext) -> None:
            deleted.append(entity_snapshot.id)

    sessions.register_handlers(background_handler=SeeDelete())
    expired = (await sessions.create(Session(expires_at=ago(10)), USER)).item
    open_ = (
        await sessions.create(Session(expires_at=ago(10), status="open"), USER)
    ).item
    later = (await sessions.create(Session(expires_at=ago(-60)), USER)).item
    await notes.create(Note(session_id=expired.id), USER)

    assert await RetentionLoop(runs).delete_expired() == 1
    await runs.run_until_queue_empty()
    await runs.stop()

    assert await sessions.get(expired.id) is None
    assert {s.id for s in await sessions.find()} == {open_.id, later.id}
    assert await notes.count() == 0
    assert deleted == []


@pytest.mark.asyncio
async def test_retention_may_run_the_handlers_of_deletes() -> None:
    database = MemoryDatabase()
    runs = RunService(database, MemoryRunOutputStore())
    uploads = EntityService(Repository(Upload, database, runs))

    class SeeDelete(EntityHandler[Upload, None], on_deleted=True):
        async def run(self, entity_snapshot: Upload, context: RunContext) -> None:
            pass

    uploads.register_handlers(background_handler=SeeDelete())
    await uploads.create(Upload(name="a.pdf"), USER)

    assert await RetentionLoop(runs).delete_expired() == 1
    await runs.run_until_queue_empty()
    await runs.stop()

    assert await uploads.count() == 0
    [run] = await runs.find_runs(entity_name="upload")
    assert run.author == Author(trigger="retention")


@pytest.mark.asyncio
async def test_entities_a_handler_is_running_on_are_left() -> None:
    runs, sessions, _ = services()
    started = asyncio.Event()
    release = asyncio.Event()

    class Hold(EntityHandler[Session, None], on_created=True):
        async def run(self, entity_snapshot: Session, context: RunContext) -> None:
            started.set()
            await release.wait()

    sessions.register_handlers(background_handler=Hold())
    held = (await sessions.create(Session(expires_at=ago(10)), USER)).item
    await runs.start(concurrency=1)
    await started.wait()

    assert await RetentionLoop(runs).delete_expired() == 0
    release.set()
    await runs.run_until_queue_empty()
    assert await RetentionLoop(runs).delete_expired() == 1
    await runs.stop()

    assert await sessions.get(held.id) is None
    assert (await runs.get_processing("session", held.id)).handlers == {}


@pytest.mark.asyncio
async def test_finished_runs_are_kept_for_keep_finished_runs() -> None:
    database = MemoryDatabase()
    output = MemoryRunOutputStore()
    runs = RunService(database, output)
    sessions = EntityService(Repository(Session, database, runs))

    class Check(EntityHandler[Session, None], on_created=True):
        async def run(self, entity_snapshot: Session, context: RunContext) -> None:
            with context.progress.step("check", "Check"):
                pass

    sessions.register_handlers(background_handler=Check())
    written = await sessions.create(Session(expires_at=ago(-60)), USER)
    await runs.run_until_queue_empty()
    await runs.stop()
    [run] = written.runs
    assert (await runs.get(run.id)).status == RunStatus.DONE

    assert await RetentionLoop(runs).delete_expired() == 0
    loop = RetentionLoop(runs, keep_finished_runs=timedelta(0))
    assert await loop.delete_expired() == 1

    assert await runs.find_runs() == []
    assert (await output.read_progress_steps(run.id, after=0)).items == []


@pytest.mark.asyncio
async def test_a_started_loop_deletes_in_the_background() -> None:
    database = MemoryDatabase()
    runs = RunService(database, MemoryRunOutputStore())
    sessions = EntityService(Repository(Session, database, runs))
    await sessions.create(Session(expires_at=ago(10)), USER)
    loop = RetentionLoop(runs, interval=timedelta(milliseconds=10))

    loop.start()
    for _ in range(100):
        if await sessions.count() == 0:
            break
        await asyncio.sleep(0.01)
    await loop.stop()

    assert await sessions.count() == 0


@pytest.mark.asyncio
async def test_a_pass_deletes_in_batches_until_none_is_left() -> None:
    runs, sessions, _ = services()
    for _ in range(5):
        await sessions.create(Session(expires_at=ago(10)), USER)

    assert await RetentionLoop(runs, batch_size=2).delete_expired() == 5
    assert await sessions.count() == 0


@pytest.mark.asyncio
async def test_before_matches_earlier_moments_only() -> None:
    _, sessions, _ = services()
    earlier = (await sessions.create(Session(expires_at=ago(10)), USER)).item
    await sessions.create(Session(expires_at=ago(-10)), USER)

    assert await sessions.find({"expires_at": Before(utc_now())}) == [earlier]


def test_retention_needs_a_moment_and_known_fields() -> None:
    with pytest.raises(TypeError, match="needs a datetime field"):

        class ByName(DomainEntity, retention=Retention(keep=timedelta(1), by="name")):
            name: str

    with pytest.raises(TypeError, match="names no fields color"):

        class ByColor(
            DomainEntity,
            retention=Retention(keep=timedelta(1), where={"color": "red"}),
        ):
            name: str
