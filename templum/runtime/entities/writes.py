from datetime import timedelta

from pydantic import BaseModel, ConfigDict

from templum.runtime.entities.entity import Entity
from templum.runtime.runs.run import Run


class WriteOptions(BaseModel):
    """Technical options of a write, next to its data.

    ``delay`` postpones the runs the write starts (``Run.not_before``);
    ``expires_in`` makes a run that has not started by then end ``expired``
    (``Run.not_after``). Waiting for the runs is not here on purpose: only an
    api client may wait, so ``wait`` lives in the HTTP request alone, and code
    inside a run cannot wait for other runs.
    """

    model_config = ConfigDict(frozen=True)

    delay: timedelta | None = None
    expires_in: timedelta | None = None


class WriteResult[TEntity: Entity](BaseModel):
    """The entity as the write left it (as it was before, for a delete) and
    the runs the write started."""

    item: TEntity
    runs: list[Run]
