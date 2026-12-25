from pydantic import BaseModel, Field, SecretStr


class PostgresConfig(BaseModel):
    """Where the database is and how many connections a replica keeps to it.
    Nested in the product's settings (``POSTGRES: PostgresConfig``), it is read
    from its env and ``.env`` files (``POSTGRES__DSN``)."""

    DSN: SecretStr = SecretStr("postgresql://localhost:5432/postgres")
    MIN_CONNECTIONS: int = Field(default=1, ge=0)
    MAX_CONNECTIONS: int = Field(default=10, ge=1)
