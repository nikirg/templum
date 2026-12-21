from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import field_validator

from templum.batteries.scheduling.cron import Cron
from templum.runtime.entities.entity import SystemEntity
from templum.runtime.entities.writes import WriteOptions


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
