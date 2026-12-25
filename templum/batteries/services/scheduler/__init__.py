"""Tasks run on schedules that are managed through the api.

A product writes its tasks as ``BaseScheduledTask`` and passes them to
``SchedulerService`` in the setup. The router is in
``templum.batteries.services.scheduler.router`` (needs the ``web`` extra), the
repository for Postgres in
``templum.batteries.services.scheduler.repositories.impl.postgres`` (the ``postgres`` extra).
"""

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
from templum.batteries.services.scheduler.service import SchedulerService

__all__ = [
    "BaseScheduleRepository",
    "BaseScheduledTask",
    "Schedule",
    "ScheduleContext",
    "ScheduleNotFound",
    "ScheduleWrite",
    "SchedulerService",
    "UnknownScheduledTask",
]
