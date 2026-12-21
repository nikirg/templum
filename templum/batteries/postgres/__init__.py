"""Postgres: the database of the entities and runs, and the store of run
outputs, for products that keep their data. Needs the ``postgres`` extra
(``templum[postgres]``).

Nest ``PostgresConfig`` in the product's settings (``POSTGRES__DSN``), create
``database = PostgresDatabase(config.POSTGRES)`` and
``PostgresRunOutputStore(database)`` in the setup, ``await
database.connect()`` in its ``init`` and ``await database.close()`` in its
``dispose``. Tables are created on first use.
"""

from templum.batteries.postgres.config import PostgresConfig
from templum.batteries.postgres.database import PostgresDatabase
from templum.batteries.postgres.run_output import PostgresRunOutputStore

__all__ = ["PostgresConfig", "PostgresDatabase", "PostgresRunOutputStore"]
