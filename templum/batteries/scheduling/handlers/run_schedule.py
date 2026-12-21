import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from templum.batteries.scheduling.cron import Cron
from templum.batteries.scheduling.entity import Schedule
from templum.runtime.clock import utc_now
from templum.runtime.entities.author import Author
from templum.runtime.entities.service import EntityService
from templum.runtime.handlers.context import RunContext
from templum.runtime.handlers.handler import EntityHandler

logger = logging.getLogger("templum.scheduling")


class RunSchedule(
    EntityHandler[Schedule, None],
    on_created=True,
    on_updated=True,
    on_deleted=True,
    cancel_previous_runs=True,
    requeue_when_interrupted=True,
):
    """The owner of one schedule: an endless run that sleeps until the next
    slot and creates the target entity on it.

    Any write of the schedule cancels the owning run and starts a new one,
    which reads the schedule afresh; deleting or disabling the schedule ends
    it. The run's lease is the ownership: a schedule has one owner across
    replicas, and the run is queued again when its replica dies.
    """

    def __init__(
        self, schedules: EntityService[Schedule], targets: list[EntityService[Any]]
    ) -> None:
        self.schedules = schedules
        self.targets = {target.entity_name: target for target in targets}

    async def run(self, entity_snapshot: Schedule, context: RunContext) -> None:
        while True:
            context.raise_if_cancel_requested()
            schedule = await self.schedules.get(entity_snapshot.id)
            if schedule is None or not schedule.enabled:
                return
            cron = Cron.parse(schedule.cron)
            timezone = ZoneInfo(schedule.timezone)
            now = utc_now()
            since = schedule.last_slot or schedule.created_at or now
            slot = cron.latest_slot_between(since, now, timezone)
            if slot is None:
                await context.sleep_until(cron.next_after(now, timezone))
                continue
            try:
                await self._create_target(schedule, slot, context)
            except Exception:
                logger.exception("schedule %s failed on slot %s", schedule.id, slot)
                await self._move_last_slot(schedule, slot, context)

    async def _create_target(
        self, schedule: Schedule, slot: datetime, context: RunContext
    ) -> None:
        """Move ``last_slot`` and create the entity in one transaction, so a
        slot creates its entity exactly once."""
        async with self.schedules.transaction():
            if not await self._move_last_slot(schedule, slot, context):
                return
            target = self.targets[schedule.target_entity]
            await target.create(
                target.entity_type.model_validate(schedule.payload),
                Author(trigger=f"schedule {schedule.id} at {slot.isoformat()}"),
                schedule.options,
            )

    async def _move_last_slot(
        self, schedule: Schedule, slot: datetime, context: RunContext
    ) -> bool:
        """Set ``last_slot`` unless the schedule changed since it was read."""
        async with self.schedules.transaction():
            current = await self.schedules.get(schedule.id)
            if current is None or current.last_slot != schedule.last_slot:
                return False
            await self.schedules.update(
                current.model_copy(update={"last_slot": slot}), context.author
            )
            return True
