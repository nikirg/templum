from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any


@dataclass(frozen=True, slots=True)
class Retention:
    """How long an entity is kept: once its moment ``by`` is older than
    ``keep``, it is deleted, when it matches ``where`` (as in ``find``).

    The run service deletes expired entities in batches in the background.
    Deleting them starts the handlers subscribed to deletes and the write
    hooks only with ``run_handlers``; otherwise they go quietly, as owned
    entities go with their owner. Either way, entities a handler is running
    on are left for the next pass.

    ``class ClaimCheck(DomainEntity, retention=Retention(keep=timedelta(days=30)))``
    """

    keep: timedelta
    by: str = "created_at"
    where: Mapping[str, Any] = field(default_factory=dict)
    run_handlers: bool = False
