from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, model_validator


class Author(BaseModel):
    """Who made a write: a user, a run or a trigger — exactly one."""

    model_config = ConfigDict(frozen=True)

    user_id: str | None = None
    run_id: UUID | None = None
    handler_class: str | None = None
    trigger: str | None = None

    @model_validator(mode="after")
    def _check_single_origin(self) -> Self:
        origins = [self.user_id, self.run_id, self.trigger]
        if sum(origin is not None for origin in origins) != 1:
            raise ValueError("exactly one of user_id, run_id, trigger is required")
        return self

    @classmethod
    def of_run(cls, run_id: UUID, handler_class: str) -> Self:
        return cls(run_id=run_id, handler_class=handler_class)
