import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from typing import Any

import pytest
import pytest_asyncio

from templum import (
    Author,
    DomainEntity,
    EntityService,
    MemoryDatabase,
    MemoryRunOutputStore,
    Repository,
    RunService,
    RunStatus,
    WriteRejected,
)
from templum.batteries.scheduling import CheckSchedulePayload, RunSchedule, Schedule

ADMIN = Author(user_id="admin")


class ReportRequest(DomainEntity):
    report_name: str
    lookback_days: int


@pytest.fixture
def database() -> MemoryDatabase:
    return MemoryDatabase()


@pytest_asyncio.fixture
async def run_service(database: MemoryDatabase) -> AsyncIterator[RunService]:
    service = RunService(
        database,
        MemoryRunOutputStore(),
        poll_interval=timedelta(milliseconds=10),
        output_flush_interval=timedelta(milliseconds=10),
    )
    yield service
    await service.stop()


@pytest.fixture
def repositories(
    run_service: RunService, database: MemoryDatabase
) -> tuple[EntityService[Schedule], EntityService[ReportRequest]]:
    schedules = EntityService(Repository(Schedule, database, run_service))
    reports = EntityService(Repository(ReportRequest, database, run_service))
    schedules.register_handlers(
        transactional_handler=CheckSchedulePayload([reports]),
        background_handler=RunSchedule(schedules, [reports]),
    )
    return schedules, reports


def every_second(payload: dict[str, Any]) -> Schedule:
    return Schedule(target_entity="report_request", payload=payload, cron="* * * * * *")


async def wait_until(condition: Callable[[], Awaitable[bool]]) -> None:
    async with asyncio.timeout(5):
        while not await condition():
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_schedule_with_invalid_payload_is_rejected(
    repositories: tuple[EntityService[Schedule], EntityService[ReportRequest]],
) -> None:
    schedules, _ = repositories

    with pytest.raises(WriteRejected):
        await schedules.create(every_second({"report_name": "aging"}), ADMIN)
    with pytest.raises(WriteRejected):
        await schedules.create(
            Schedule(target_entity="unknown", payload={}, cron="* * * * *"), ADMIN
        )

    assert await schedules.find() == []


@pytest.mark.asyncio
async def test_schedule_creates_entity_on_slot_until_disabled(
    run_service: RunService,
    repositories: tuple[EntityService[Schedule], EntityService[ReportRequest]],
) -> None:
    schedules, reports = repositories
    payload = {"report_name": "aging", "lookback_days": 30}
    written = await schedules.create(every_second(payload), ADMIN)
    owner = next(run for run in written.runs if run.handler_class == "RunSchedule")
    await run_service.start(concurrency=1)

    async def report_created() -> bool:
        return bool(await reports.find())

    await wait_until(report_created)
    [report] = await reports.find()
    schedule = await schedules.get(written.item.id)
    assert report.lookback_days == 30
    assert report.created_by is not None
    assert report.created_by.trigger is not None
    assert report.created_by.trigger.startswith(f"schedule {written.item.id} at ")
    assert schedule is not None and schedule.last_slot is not None

    disabled = await schedules.update(
        schedule.model_copy(update={"enabled": False}), ADMIN
    )
    [restarted] = [run for run in disabled.runs if run.handler_class == "RunSchedule"]

    async def stopped() -> bool:
        return (await run_service.get(restarted.id)).status == RunStatus.DONE

    await wait_until(stopped)
    assert (await run_service.get(owner.id)).status == RunStatus.CANCELLED
