from abc import ABC, abstractmethod

from pydantic import BaseModel, ConfigDict

from templum.runtime.entities.author import Author
from templum.runtime.entities.entity import Entity
from templum.runtime.runs.run import WriteOperation


class EntityWrite(BaseModel):
    """One write of one entity: the entity as the write left it (as it was
    before, for a delete), what changed and who wrote it."""

    model_config = ConfigDict(frozen=True)

    entity_snapshot: Entity
    operation: WriteOperation
    changed_fields: list[str]
    author: Author

    @property
    def entity_name(self) -> str:
        return self.entity_snapshot.entity_name


class BaseWriteHook(ABC):
    """Sees every write of every entity, inside the write's transaction, after
    the write's runs are created: what it writes commits or rolls back with
    the write, and an error it raises rejects the write.

    For mechanisms about all entities at once (webhooks, audit), never for
    business logic, which belongs in handlers of one entity. It must be quick
    and must not call the outside: it holds the transaction open. Its own
    writes reach every hook again, so it skips them.
    """

    @abstractmethod
    async def on_write(self, write: EntityWrite) -> None: ...
