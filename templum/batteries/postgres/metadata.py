"""The tables of entities and runs as SQLAlchemy metadata: what the product's
migrations (Alembic) compare the database with. templum itself never changes
the schema of the database.

``migrations/env.py``::

    target_metadata = sqlalchemy_metadata([Order, Payer, User])
"""

from collections.abc import Collection, Iterable, Mapping

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    Double,
    ForeignKeyConstraint,
    Identity,
    Index,
    Interval,
    LargeBinary,
    MetaData,
    Numeric,
    Table,
    Text,
    Time,
)
from sqlalchemy import Column as SqlColumn
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TIMESTAMP, UUID
from sqlalchemy.types import TypeEngine

from templum.batteries.postgres.names import constraint_name
from templum.runtime.entities.entity import Entity
from templum.runtime.entities.table import entity_table_schema
from templum.runtime.runs.tables import RUN_TABLE_SCHEMAS
from templum.runtime.storage.base import Column, ColumnType, TableSchema

PROGRESS_STEPS = "run_progress_steps"
STREAM_CHUNKS = "run_stream_chunks"

_TYPES: dict[ColumnType, TypeEngine] = {
    ColumnType.TEXT: Text(),
    ColumnType.INTEGER: BigInteger(),
    ColumnType.FLOAT: Double(),
    ColumnType.DECIMAL: Numeric(),
    ColumnType.BOOLEAN: Boolean(),
    ColumnType.UUID: UUID(as_uuid=True),
    ColumnType.TIMESTAMP: TIMESTAMP(timezone=True),
    ColumnType.DATE: Date(),
    ColumnType.TIME: Time(),
    ColumnType.INTERVAL: Interval(),
    ColumnType.BYTES: LargeBinary(),
    ColumnType.JSON: JSONB(),
}


def sql_type(column_type: ColumnType) -> str:
    """The Postgres type of a column type, as a query casts to it."""
    return str(_TYPES[column_type].compile(dialect=postgresql.dialect()))


def sqlalchemy_metadata(
    entity_types: Iterable[type[Entity]],
    *,
    in_other_databases: Iterable[type[Entity]] = (),
) -> MetaData:
    """The tables of ``entity_types``, of runs and of run outputs.

    A reference to an entity among ``entity_types`` is a foreign key; to one
    among ``in_other_databases`` (kept in Redis, say), a plain column the
    repository checks. A reference to any other entity is refused: it is
    an entity forgotten in the list, whose foreign key would be lost.
    """
    entity_types = list(entity_types)
    elsewhere = {entity_type.entity_name for entity_type in in_other_databases}
    schemas = {
        entity_type.entity_name: entity_table_schema(entity_type)
        for entity_type in entity_types
    }
    for entity_type in entity_types:
        for reference in schemas[entity_type.entity_name].references:
            if reference.target not in schemas and reference.target not in elsewhere:
                raise ValueError(
                    f"{entity_type.__name__}.{reference.column} refers to "
                    f"{reference.target}, which is in neither entity_types "
                    "nor in_other_databases"
                )
    return metadata_of({**RUN_TABLE_SCHEMAS, **schemas})


def metadata_of(schemas: Mapping[str, TableSchema]) -> MetaData:
    """The tables of ``schemas`` and of run outputs."""
    metadata = MetaData()
    for name, schema in schemas.items():
        _table(metadata, name, schema, in_database=schemas.keys())
    for name in (PROGRESS_STEPS, STREAM_CHUNKS):
        Table(
            name,
            metadata,
            SqlColumn("position", BigInteger, Identity(), primary_key=True),
            SqlColumn("run_id", UUID(as_uuid=True), nullable=False),
            SqlColumn("item", JSONB, nullable=False),
            Index(constraint_name(name, "run_id"), "run_id", "position"),
        )
    return metadata


def _table(
    metadata: MetaData,
    name: str,
    schema: TableSchema,
    in_database: Collection[str],
) -> Table:
    table = Table(
        name,
        metadata,
        *(_column(column) for column in schema.columns),
    )
    for indexed in schema.indexes:
        _index(table, schema, indexed)
    for reference in schema.references:
        if reference.target not in in_database:
            continue  # in another database: the repository checks it
        # Added after all tables, so references may go both ways.
        table.append_constraint(
            ForeignKeyConstraint(
                [reference.column],
                [f"{reference.target}.id"],
                name=f"{constraint_name(name, reference.column)}_fk",
                ondelete="CASCADE" if reference.cascade else "NO ACTION",
                deferrable=True,
                initially="DEFERRED",
                use_alter=True,
            )
        )
    return table


def _column(column: Column) -> SqlColumn:
    column_type = _TYPES[column.type]
    if column.array:
        column_type = ARRAY(column_type)
    return SqlColumn(
        column.name,
        column_type,
        primary_key=column.name == "id",
        nullable=column.nullable,
    )


def _index(table: Table, schema: TableSchema, columns: tuple[str, ...]) -> Index:
    """A gin index for one array or json column, which `Has` and nested
    matches use; a btree index otherwise."""
    name = constraint_name(table.name, "_".join(columns))
    single = schema.column(columns[0]) if len(columns) == 1 else None
    if single is not None and single.array:
        return Index(name, table.c[single.name], postgresql_using="gin")
    if single is not None and single.type is ColumnType.JSON:
        return Index(
            name,
            table.c[single.name],
            postgresql_using="gin",
            postgresql_ops={single.name: "jsonb_path_ops"},
        )
    return Index(name, *(table.c[column] for column in columns))
