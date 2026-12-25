from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import AfterValidator, BaseModel, Field

from templum.batteries.scheduler.cron import Cron


def _check_cron(expression: str) -> str:
    # Also refuses the 31st of February, which is well-formed but never comes.
    Cron.parse(expression).next_after(datetime.now(UTC), UTC)
    return expression


class ScheduleWrite(BaseModel):
    """What a caller decides about a schedule."""

    task: str
    cron: Annotated[str, AfterValidator(_check_cron)] = Field(examples=["0 9 * * 1-5"])


class Schedule(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    task: str
    cron: str
    next_run_at: datetime
    previous_run_at: datetime | None = None
    """The moment the latest run was planned for; the run may have failed."""
