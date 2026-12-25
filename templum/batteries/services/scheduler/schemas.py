from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator

from templum.batteries.services.scheduler.cron import Cron


class ScheduleWrite(BaseModel):
    """What a caller decides about a schedule."""

    task: str
    cron: str = Field(examples=["0 9 * * 1-5"])

    @field_validator("cron")
    @classmethod
    def _check_cron(cls, expression: str) -> str:
        # Also refuses the 31st of February, well-formed but never coming.
        Cron.parse(expression).next_after(datetime.now(UTC), UTC)
        return expression


class Schedule(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    task: str
    cron: str
    next_run_at: datetime
    previous_run_at: datetime | None = None
    """The moment the latest run was planned for; the run may have failed."""
