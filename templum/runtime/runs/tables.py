from templum.runtime.runs.processing import EntityHandlerState
from templum.runtime.runs.run import Run
from templum.runtime.storage.base import Column, ColumnType, TableSchema
from templum.runtime.storage.schema import model_columns

RUNS = "runs"
HANDLER_STATES = "entity_handler_states"

# The tables of the runtime itself, next to the tables of the entities.
RUN_TABLE_SCHEMAS: dict[str, TableSchema] = {
    RUNS: TableSchema(
        columns=model_columns(Run),
        indexes=(
            ("status", "created_at"),
            ("status", "finished_at"),
            ("entity_name", "entity_id"),
            ("handler_class", "entity_id"),
            ("author",),
        ),
    ),
    # A state is named by its entity and handler:
    # "<entity_name>:<entity_id>:<handler_class>".
    HANDLER_STATES: TableSchema(
        columns=(Column("id", ColumnType.TEXT), *model_columns(EntityHandlerState)),
        indexes=(("entity_name", "entity_id"),),
    ),
}
