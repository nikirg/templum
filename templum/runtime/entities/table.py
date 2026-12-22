from templum.runtime.entities.entity import Entity
from templum.runtime.entities.references import references_of, row_references
from templum.runtime.entities.retention import Retention
from templum.runtime.storage.base import TableSchema
from templum.runtime.storage.schema import model_columns


def entity_table_schema(entity_type: type[Entity]) -> TableSchema:
    """The table of an entity: a column per field; the order of ``find``,
    references and the moment of retention indexed."""
    indexed = [("created_at",)]
    indexed += [(reference.field,) for reference in references_of(entity_type)]
    if entity_type.retention is not None:
        indexed.append((entity_type.retention.by,))
    retention = entity_type.retention
    if retention is None or not expires_as_rows(retention):
        retention = None
    return TableSchema(
        columns=model_columns(entity_type),
        references=tuple(row_references(entity_type)),
        indexes=tuple(dict.fromkeys(indexed)),
        expire_after=retention.keep if retention is not None else None,
        expire_on_update=retention is not None and retention.by == "updated_at",
    )


def expires_as_rows(retention: Retention) -> bool:
    """Whether a database that expires rows itself can keep this retention:
    by the moment of the insert or of the last write, of every entity, without
    handlers."""
    return (
        retention.by in ("created_at", "updated_at")
        and not retention.where
        and not retention.run_handlers
    )
