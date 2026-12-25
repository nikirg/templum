from abc import abstractmethod
from datetime import datetime

from templum.batteries.integrations.repositories.base import BaseRepository
from templum.batteries.services.scheduler.schemas import Schedule


class BaseScheduleRepository(BaseRepository[Schedule]):
    @abstractmethod
    async def get_all(self) -> list[Schedule]: ...

    @abstractmethod
    async def take(
        self, schedule: Schedule, run_at: datetime, next_run_at: datetime
    ) -> bool:
        """Move the schedule on: ``run_at`` becomes its ``previous_run_at``.
        False when the stored schedule is no longer as given: another replica
        took the run, or the schedule was changed or deleted. Must be atomic:
        of several replicas exactly one gets True."""
