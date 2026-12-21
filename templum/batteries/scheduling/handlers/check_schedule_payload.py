from typing import Any

from pydantic import ValidationError

from templum.batteries.scheduling.entity import Schedule
from templum.runtime.entities.errors import WriteRejected
from templum.runtime.entities.service import EntityService
from templum.runtime.handlers.context import RunContext
from templum.runtime.handlers.handler import TransactionalEntityHandler


class CheckSchedulePayload(
    TransactionalEntityHandler[Schedule, None],
    on_created=True,
    on_updated=(Schedule.target_entity, Schedule.payload),
):
    """Rejects a schedule whose payload would not make a valid target entity,
    so a broken schedule is refused at the write, not on its slot."""

    def __init__(self, targets: list[EntityService[Any]]) -> None:
        self.targets = {target.entity_name: target for target in targets}

    async def run(self, entity_snapshot: Schedule, context: RunContext) -> None:
        target = self.targets.get(entity_snapshot.target_entity)
        if target is None:
            raise WriteRejected(
                f"{entity_snapshot.target_entity} cannot be scheduled; "
                f"schedulable: {', '.join(sorted(self.targets))}"
            )
        try:
            target.entity_type.model_validate(entity_snapshot.payload)
        except ValidationError as error:
            raise WriteRejected(
                f"the payload is not a valid {target.entity_name}: {error}"
            )
