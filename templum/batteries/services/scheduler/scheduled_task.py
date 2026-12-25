from abc import ABC, abstractmethod
from datetime import datetime
from typing import ClassVar
from uuid import UUID

from pydantic import BaseModel


class ScheduleContext(BaseModel):
    schedule_id: UUID
    scheduled_at: datetime
    """The moment the run was planned for; it may start later. Of several runs
    missed while the app was down only the latest is made."""
    previous_scheduled_at: datetime | None
    """The same of the run before, None in the first one."""


class BaseScheduledTask(ABC):
    """What to do on a schedule. ``name`` is how schedules refer to it. The
    product takes the dependencies it needs in ``__init__``."""

    name: ClassVar[str]

    @abstractmethod
    async def run(self, context: ScheduleContext) -> None:
        """An error is logged, and the next run comes on schedule. A run cut
        off by a stop of the app is not repeated: push long work to a queue."""
