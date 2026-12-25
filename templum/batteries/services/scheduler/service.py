import asyncio
import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta, tzinfo
from uuid import UUID

from templum.batteries.integrations.repositories.exceptions import ItemNotFound
from templum.batteries.services.scheduler.cron import Cron
from templum.batteries.services.scheduler.exceptions import (
    ScheduleNotFound,
    UnknownScheduledTask,
)
from templum.batteries.services.scheduler.repositories.base import (
    BaseScheduleRepository,
)
from templum.batteries.services.scheduler.scheduled_task import (
    BaseScheduledTask,
    ScheduleContext,
)
from templum.batteries.services.scheduler.schemas import Schedule, ScheduleWrite
from templum.runtime.background_loop import BackgroundLoop
from templum.runtime.clock import utc_now
from templum.runtime.service import BaseService

logger = logging.getLogger("templum.scheduler")

_PAUSE_AFTER_ERROR_SECONDS = 1


class _Follower:
    """The coroutine that waits for the runs of one schedule."""

    def __init__(self, schedule: Schedule) -> None:
        self.schedule = schedule
        self.changed = asyncio.Event()
        self.coroutine: asyncio.Task[None] | None = None


class SchedulerService(BaseService):
    """Keeps schedules and runs their tasks.

    Every schedule has a coroutine that sleeps until its next run. Once in
    ``refresh_interval`` the list is read again, to learn of schedules made
    through other replicas. Replicas agree through the repository, so a run is
    made by one of them. Cron expressions are read in ``timezone``.

    Register it last: it starts after the services its tasks use, and stops
    before them, cancelling the runs in progress.
    """

    def __init__(
        self,
        repository: BaseScheduleRepository,
        tasks: Sequence[BaseScheduledTask],
        timezone: tzinfo = UTC,
        refresh_interval: timedelta = timedelta(minutes=1),
    ) -> None:
        self._repository = repository
        self._tasks = {task.name: task for task in tasks}
        if len(self._tasks) != len(tasks):
            raise ValueError("scheduled tasks must have different names")
        self._timezone = timezone
        self._refresh_interval = refresh_interval
        self._followers: dict[UUID, _Follower] = {}
        self._refreshing = BackgroundLoop(self._refresh)

    async def init(self) -> None:
        await self._refreshing.init()

    async def dispose(self) -> None:
        await self._refreshing.dispose()
        coroutines = [
            follower.coroutine
            for follower in self._followers.values()
            if follower.coroutine is not None
        ]
        self._followers.clear()
        for coroutine in coroutines:
            coroutine.cancel()
        await asyncio.gather(*coroutines, return_exceptions=True)

    async def get(self, schedule_id: UUID) -> Schedule:
        schedule = await self._repository.get(schedule_id)
        if schedule is None:
            raise ScheduleNotFound(f"no schedule {schedule_id}")
        return schedule

    async def get_page(self, limit: int = 100, offset: int = 0) -> list[Schedule]:
        return await self._repository.get_page(limit, offset)

    async def create(self, data: ScheduleWrite) -> Schedule:
        self._check_task(data.task)
        schedule = Schedule(
            task=data.task, cron=data.cron, next_run_at=self._next_run_at(data.cron)
        )
        await self._repository.create(schedule)
        self._follow(schedule)
        return schedule

    async def update(self, schedule_id: UUID, data: ScheduleWrite) -> Schedule:
        self._check_task(data.task)
        current = await self.get(schedule_id)
        schedule = current.model_copy(
            update={
                "task": data.task,
                "cron": data.cron,
                "next_run_at": self._next_run_at(data.cron),
            }
        )
        try:
            await self._repository.update(schedule)
        except ItemNotFound as error:
            raise ScheduleNotFound(f"no schedule {schedule_id}") from error
        self._follow(schedule)
        return schedule

    async def delete(self, schedule_id: UUID) -> None:
        """A run in progress goes on to its end."""
        await self._repository.delete(schedule_id)
        if follower := self._followers.get(schedule_id):
            follower.changed.set()

    def _check_task(self, name: str) -> None:
        if name not in self._tasks:
            raise UnknownScheduledTask(f"no scheduled task {name!r}")

    def _next_run_at(self, cron: str) -> datetime:
        return Cron.parse(cron).next_after(utc_now(), self._timezone)

    async def _refresh(self) -> None:
        for schedule in await self._repository.get_all():
            self._follow(schedule)
        await asyncio.sleep(self._refresh_interval.total_seconds())

    def _follow(self, schedule: Schedule) -> None:
        """Have a coroutine wait for the schedule as it is now."""
        follower = self._followers.get(schedule.id)
        if follower is not None:
            if follower.schedule != schedule:
                follower.changed.set()
            return
        # A task of another version of the app: its replicas run it.
        if schedule.task not in self._tasks:
            logger.warning(
                "schedule %s is for an unknown task %r", schedule.id, schedule.task
            )
            return
        follower = _Follower(schedule)
        self._followers[schedule.id] = follower
        follower.coroutine = asyncio.create_task(self._wait_and_run(follower))

    async def _wait_and_run(self, follower: _Follower) -> None:
        schedule_id = follower.schedule.id
        while True:
            try:
                follower.changed.clear()
                schedule = await self._repository.get(schedule_id)
                if schedule is None or schedule.task not in self._tasks:
                    del self._followers[schedule_id]
                    return
                follower.schedule = schedule
                if not await _wait_until(schedule.next_run_at, follower.changed):
                    await self._run_if_taken(schedule)
            except Exception:
                logger.exception("following schedule %s failed", schedule_id)
                await asyncio.sleep(_PAUSE_AFTER_ERROR_SECONDS)

    async def _run_if_taken(self, schedule: Schedule) -> None:
        now = utc_now()
        # The clock may have been set back while waiting.
        if now < schedule.next_run_at:
            return
        cron = Cron.parse(schedule.cron)
        missed = cron.latest_slot_between(schedule.next_run_at, now, self._timezone)
        run_at = missed or schedule.next_run_at
        next_run_at = cron.next_after(now, self._timezone)
        if not await self._repository.take(schedule, run_at, next_run_at):
            return
        context = ScheduleContext(
            schedule_id=schedule.id,
            scheduled_at=run_at,
            previous_scheduled_at=schedule.previous_run_at,
        )
        try:
            await self._tasks[schedule.task].run(context)
        except Exception:
            logger.exception(
                "scheduled task %s failed (schedule %s)", schedule.task, schedule.id
            )


async def _wait_until(moment: datetime, changed: asyncio.Event) -> bool:
    """True when ``changed`` was set before the moment came."""
    try:
        async with asyncio.timeout((moment - utc_now()).total_seconds()):
            await changed.wait()
    except TimeoutError:
        return False
    return True
