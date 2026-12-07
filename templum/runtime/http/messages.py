from datetime import timedelta

from pydantic import BaseModel

from templum.runtime.entities.entity import Entity
from templum.runtime.entities.writes import WriteOptions
from templum.runtime.runs.processing import EntityProcessing
from templum.runtime.runs.run import Run


class WriteRequest[TData](BaseModel):
    """The body of a write: the data the router turns into the entity, the
    write options, and how long the api waits for the runs the write starts
    before answering."""

    data: TData
    options: WriteOptions = WriteOptions()
    wait: timedelta | None = None


class DeleteRequest(BaseModel):
    options: WriteOptions = WriteOptions()
    wait: timedelta | None = None


class EntityResponse[TEntity: Entity](BaseModel):
    """An entity and what the handlers are doing with it."""

    item: TEntity
    processing: EntityProcessing


class EntityWriteResponse[TEntity: Entity](BaseModel):
    """The entity as the write left it and the runs the write started."""

    item: TEntity
    runs: list[Run]


class EntityPage[TEntity: Entity](BaseModel):
    items: list[TEntity]
