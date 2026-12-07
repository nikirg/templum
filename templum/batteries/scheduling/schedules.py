import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import ValidationError, field_validator

from templum.batteries.scheduling.cron import Cron
from templum.runtime.clock import utc_now
from templum.runtime.entities.author import Author
from templum.runtime.entities.entity import SystemEntity
from templum.runtime.entities.errors import WriteRejected
from templum.runtime.entities.service import EntityService
from templum.runtime.entities.writes import WriteOptions
from templum.runtime.handlers.context import RunContext
from templum.runtime.handlers.handler import EntityHandler, TransactionalEntityHandler

logger = logging.getLogger("templum.scheduling")


class Schedule(SystemEntity, handlers_allowed=True):
    """Creates one ``target_entity`` from ``payload`` on every slot of
    ``cron`` (on the wall clock of ``timezone``), with ``options`` as the
    write options. Missed slots collapse into the latest one; ``last_slot``
    is the last slot that created an entity.

    A schedule has no code: what happens on a slot is the handlers of the
    created entity. Parameters that depend on time must be relative to the
    entity's creation (``as_of`` empty → the creation date).
    """

    target_entity: str
    payload: dict[str, Any]
    cron: str
    timezone: str = "UTC"
    enabled: bool = True
    options: WriteOptions = WriteOptions()
    last_slot: datetime | None = None

    @field_validator("cron")
    @classmethod
    def _check_cron(cls, cron: str) -> str:
        Cron.parse(cron)
        return cron

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, timezone: str) -> str:
        ZoneInfo(timezone)
        return timezone


class CheckSchedulePayload(
    TransactionalEntityHandler[Schedule, None],
    on_created=True,
    on_updated=(Schedule.target_entity, Schedule.payload),
):
    """Rejects a schedule whose payload would not make a valid target entity,
    so a broken schedule is refused at the write, not on its slot."""

    def __init__(self, targets: list[EntityService[Any]]) -> None:
        self.targets = {target.entity_name: target for target in targets}

    async def run(self, entity_snapshot: Schedule, context: RunContext) -> None:
        target = self.targets.get(entity_snapshot.target_entity)
        if target is None:
            raise WriteRejected(
                f"{entity_snapshot.target_entity} cannot be scheduled; "
                f"schedulable: {', '.join(sorted(self.targets))}"
            )
        try:
            target.entity_type.model_validate(entity_snapshot.payload)
        except ValidationError as error:
            raise WriteRejected(
                f"the payload is not a valid {target.entity_name}: {error}"
            )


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
