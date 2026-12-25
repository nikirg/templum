"""Tasks run on schedules that are managed through the api.

A product writes its tasks as ``BaseScheduledTask`` and passes them to
``SchedulerService`` in the setup. The router is in
``templum.batteries.scheduler.router`` (needs the ``web`` extra), the
repository for Postgres in
``templum.batteries.scheduler.repositories.postgres`` (the ``postgres`` extra).
"""

from templum.batteries.scheduler.exceptions import (
    ScheduleNotFound,
    UnknownScheduledTask,
)
from templum.batteries.scheduler.repositories.base import BaseScheduleRepository
from templum.batteries.scheduler.scheduled_task import (
    BaseScheduledTask,
    ScheduleContext,
)
from templum.batteries.scheduler.schemas import Schedule, ScheduleWrite
from templum.batteries.scheduler.service import SchedulerService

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
