from pydantic import BaseModel, SecretStr


class RedisConfig(BaseModel):
    """Nested in the product's settings (``REDIS: RedisConfig``), it is read
    from its env (``REDIS__URL``). kvrocks needs ``?protocol=2`` in the url."""

    URL: SecretStr = SecretStr("redis://localhost:6379/0")
