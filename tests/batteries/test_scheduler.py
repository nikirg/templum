import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

from templum import DependencySetup
from templum.batteries.integrations.connections.postgres import PostgresPool
from templum.batteries.services.scheduler import (
    BaseScheduledTask,
    BaseScheduleRepository,
    Schedule,
    ScheduleContext,
    SchedulerService,
    ScheduleWrite,
)
from templum.batteries.services.scheduler.repositories.impl.postgres import (
    PostgresScheduleRepository,
)
from templum.batteries.services.scheduler.router import schedule_router
from tests.apis import api_with

EVERY_SECOND = "* * * * * *"
ONCE_A_YEAR = "0 0 1 1 *"


class RecordRun(BaseScheduledTask):
    name = "record_run"

    def __init__(self, duration: timedelta = timedelta(0)) -> None:
        self.started: list[ScheduleContext] = []
        self.finished = 0
        self._duration = duration

    async def run(self, context: ScheduleContext) -> None:
        self.started.append(context)
        await asyncio.sleep(self._duration.total_seconds())
        self.finished += 1


class FailOnce(RecordRun):
    async def run(self, context: ScheduleContext) -> None:
        await super().run(context)
        if len(self.started) == 1:
            raise OSError("no network")


@pytest_asyncio.fixture
async def repository(pool: PostgresPool) -> PostgresScheduleRepository:
    async with pool.connection() as connection:
        await connection.execute("""
            CREATE TABLE schedules (
                id uuid PRIMARY KEY,
                task text NOT NULL,
                cron text NOT NULL,
                next_run_at timestamptz NOT NULL,
                previous_run_at timestamptz
            )
        """)
    return PostgresScheduleRepository(pool)


@asynccontextmanager
async def running(
    repository: BaseScheduleRepository,
    task: BaseScheduledTask,
    refresh_interval: timedelta = timedelta(minutes=1),
) -> AsyncGenerator[SchedulerService]:
    scheduler = SchedulerService(repository, [task], refresh_interval=refresh_interval)
    await scheduler.init()
    try:
        yield scheduler
    finally:
        await scheduler.dispose()


async def wait_for(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


def overdue(cron: str = ONCE_A_YEAR) -> Schedule:
    return Schedule(
        task="record_run",
        cron=cron,
        next_run_at=datetime.now(UTC) - timedelta(hours=1),
    )


@pytest.mark.asyncio
async def test_created_schedule_runs_on_time_and_again(
    repository: PostgresScheduleRepository,
) -> None:
    task = RecordRun()
    async with running(repository, task) as scheduler:
        schedule = await scheduler.create(
            ScheduleWrite(task="record_run", cron=EVERY_SECOND)
        )
        await wait_for(lambda: len(task.started) == 2)

    first, second = task.started
    assert first.scheduled_at == schedule.next_run_at
    assert first.previous_scheduled_at is None
    assert second.previous_scheduled_at == first.scheduled_at
    assert second.scheduled_at > first.scheduled_at


@pytest.mark.asyncio
async def test_runs_missed_while_down_become_one_run_for_the_latest(
    repository: PostgresScheduleRepository,
) -> None:
    started_at = datetime.now(UTC)
    minutely = overdue(cron="* * * * *")
    await repository.create(minutely)
    task = RecordRun()

    async with running(repository, task):
        await wait_for(lambda: len(task.started) == 1)
        await asyncio.sleep(0.05)

    assert len(task.started) == 1
    assert task.started[0].scheduled_at > started_at - timedelta(minutes=1)
    stored = await repository.get(minutely.id)
    assert stored is not None
    assert stored.previous_run_at == task.started[0].scheduled_at
    assert stored.next_run_at > started_at


@pytest.mark.asyncio
async def test_replicas_make_a_run_once(
    repository: PostgresScheduleRepository,
) -> None:
    for _ in range(10):
        await repository.create(overdue())
    first, second = RecordRun(), RecordRun()

    async with running(repository, first), running(repository, second):
        await wait_for(lambda: len(first.started) + len(second.started) >= 10)
        await asyncio.sleep(0.1)

    ids = [run.schedule_id for run in first.started + second.started]
    assert len(ids) == len(set(ids)) == 10


@pytest.mark.asyncio
async def test_schedule_made_through_another_replica_is_found(
    repository: PostgresScheduleRepository,
) -> None:
    task = RecordRun()
    async with running(repository, task, refresh_interval=timedelta(milliseconds=20)):
        await asyncio.sleep(0.05)
        await repository.create(overdue())
        await wait_for(lambda: len(task.started) == 1)


@pytest.mark.asyncio
async def test_failed_run_does_not_stop_the_schedule(
    repository: PostgresScheduleRepository, caplog: pytest.LogCaptureFixture
) -> None:
    task = FailOnce()
    await repository.create(overdue(cron=EVERY_SECOND))

    async with running(repository, task):
        await wait_for(lambda: len(task.started) == 2)

    assert "scheduled task record_run failed" in caplog.text


@pytest.mark.asyncio
async def test_changed_schedule_does_not_wait_for_its_old_time(
    repository: PostgresScheduleRepository,
) -> None:
    task = RecordRun()
    async with running(repository, task) as scheduler:
        schedule = await scheduler.create(
            ScheduleWrite(task="record_run", cron=ONCE_A_YEAR)
        )
        await asyncio.sleep(0.05)
        await scheduler.update(
            schedule.id, ScheduleWrite(task="record_run", cron=EVERY_SECOND)
        )
        await wait_for(lambda: len(task.started) == 1)


@pytest.mark.asyncio
async def test_deleting_lets_the_run_finish_and_makes_no_more(
    repository: PostgresScheduleRepository,
) -> None:
    task = RecordRun(duration=timedelta(milliseconds=100))
    schedule = overdue(cron=EVERY_SECOND)
    await repository.create(schedule)

    async with running(repository, task) as scheduler:
        await wait_for(lambda: len(task.started) == 1)
        await scheduler.delete(schedule.id)
        await wait_for(lambda: task.finished == 1)
        await asyncio.sleep(1.2)

    assert len(task.started) == 1


@pytest.mark.asyncio
async def test_schedule_of_an_unknown_task_is_left_for_other_replicas(
    repository: PostgresScheduleRepository,
) -> None:
    schedule = overdue().model_copy(update={"task": "newer_task"})
    await repository.create(schedule)

    async with running(repository, RecordRun()):
        await asyncio.sleep(0.1)

    assert await repository.get(schedule.id) == schedule


def test_tasks_of_one_name_are_refused(pool: PostgresPool) -> None:
    with pytest.raises(ValueError, match="different names"):
        SchedulerService(PostgresScheduleRepository(pool), [RecordRun(), RecordRun()])


class MemoryScheduleRepository(BaseScheduleRepository):
    """Enough for the router: TestClient has an event loop of its own, which
    the pool of the fixture cannot serve."""

    def __init__(self) -> None:
        self.schedules = {}

    async def get(self, id):
        return self.schedules.get(id)

    async def get_many(self, ids):
        return [self.schedules[id] for id in ids if id in self.schedules]

    async def get_all(self):
        return list(self.schedules.values())

    async def get_page(self, limit=100, offset=0):
        return list(self.schedules.values())[offset : offset + limit]

    async def create(self, item):
        self.schedules[item.id] = item

    async def update(self, item):
        self.schedules[item.id] = item

    async def delete(self, id):
        self.schedules.pop(id, None)

    async def take(self, schedule, run_at, next_run_at):
        return False


def test_schedules_are_managed_through_the_api() -> None:
    class AppSetup(DependencySetup):
        def __init__(self) -> None:
            scheduler_service = SchedulerService(
                MemoryScheduleRepository(), [RecordRun()]
            )
            self.register(scheduler_service)

    with TestClient(api_with(AppSetup(), schedule_router)) as client:
        body = {"task": "record_run", "cron": ONCE_A_YEAR}
        created = client.post("/schedules", json=body)
        assert created.status_code == 201
        path = f"/schedules/{created.json()['id']}"

        changed = client.put(path, json=body | {"cron": "0 9 * * 1-5"})
        assert changed.json()["cron"] == "0 9 * * 1-5"
        assert client.get("/schedules").json() == [changed.json()]
        for wrong in (
            {"task": "no_such"},
            {"cron": "61 * * * *"},
            {"cron": "0 0 31 2 *"},
        ):
            assert client.post("/schedules", json=body | wrong).status_code == 422

        assert client.delete(path).status_code == 204
        assert client.get(path).status_code == 404
        assert client.put(path, json=body).status_code == 404
