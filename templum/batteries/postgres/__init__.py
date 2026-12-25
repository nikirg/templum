"""Repositories in Postgres. Needs the ``postgres`` extra
(``templum[postgres]``).

The setup creates and registers one ``PostgresPool(config.POSTGRES)`` and
passes it to the services; each creates its own repositories over it. Tables
are created by the product's migrations.
"""

from templum.batteries.postgres.config import PostgresConfig
from templum.batteries.postgres.pool import PostgresPool
from templum.batteries.postgres.repository import PostgresRepository

__all__ = ["PostgresConfig", "PostgresPool", "PostgresRepository"]
