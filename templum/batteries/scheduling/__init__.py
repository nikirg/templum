"""Schedules: system entities that create an entity on every cron slot.

Create ``EntityService(Repository(Schedule, ...))`` and register its handlers:
``transactional_handler=CheckSchedulePayload(targets)`` and
``background_handler=RunSchedule(schedules, targets)``, where ``targets`` are
the services of the entities a schedule may create.
"""

from templum.batteries.scheduling.cron import Cron
from templum.batteries.scheduling.entity import Schedule
from templum.batteries.scheduling.handlers.check_schedule_payload import (
    CheckSchedulePayload,
)
from templum.batteries.scheduling.handlers.run_schedule import RunSchedule

__all__ = ["CheckSchedulePayload", "Cron", "RunSchedule", "Schedule"]
