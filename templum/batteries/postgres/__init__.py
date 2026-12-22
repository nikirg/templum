"""Postgres: the database of the entities and runs, and the store of run
outputs, for products that keep their data. Needs the ``postgres`` extra
(``templum[postgres]``).

Nest ``PostgresConfig`` in the product's settings (``POSTGRES__DSN``), create
``database = PostgresDatabase(config.POSTGRES)`` and
``PostgresRunOutputStore(database)`` in the setup, ``await
database.connect()`` in its ``init`` and ``await database.close()`` in its
``dispose``.

templum never changes the schema of the database: the product's migrations do.
``sqlalchemy_metadata([...entities])`` is the target of Alembic's
autogenerate; ``database.create_tables()`` creates the declared tables in
tests and local runs. Needs ``sqlalchemy`` (in the extra); Alembic is the
product's own dependency.
"""

from templum.batteries.postgres.config import PostgresConfig
from templum.batteries.postgres.database import PostgresDatabase
from templum.batteries.postgres.metadata import sqlalchemy_metadata
from templum.batteries.postgres.run_output import PostgresRunOutputStore

__all__ = [
    "PostgresConfig",
    "PostgresDatabase",
    "PostgresRunOutputStore",
    "sqlalchemy_metadata",
]
