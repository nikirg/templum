from datetime import datetime

from templum.batteries.integrations.repositories.impl.postgres import PostgresRepository
from templum.batteries.services.scheduler.repositories.base import (
    BaseScheduleRepository,
)
from templum.batteries.services.scheduler.schemas import Schedule


class PostgresScheduleRepository(PostgresRepository[Schedule], BaseScheduleRepository):
    """The table is created by a migration of the product::

    CREATE TABLE schedules (
        id uuid PRIMARY KEY,
        task text NOT NULL,
        cron text NOT NULL,
        next_run_at timestamptz NOT NULL,
        previous_run_at timestamptz
    )
    """

    async def get_all(self) -> list[Schedule]:
        return await self._fetch("SELECT * FROM schedules")

    async def take(
        self, schedule: Schedule, run_at: datetime, next_run_at: datetime
    ) -> bool:
        status = await self._execute(
            """
            UPDATE schedules SET previous_run_at = $1, next_run_at = $2
            WHERE id = $3 AND task = $4 AND cron = $5 AND next_run_at = $6
            """,
            run_at,
            next_run_at,
            schedule.id,
            schedule.task,
            schedule.cron,
            schedule.next_run_at,
        )
        return status == "UPDATE 1"
