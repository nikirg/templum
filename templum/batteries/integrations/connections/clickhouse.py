from pydantic import BaseModel, SecretStr

from templum.runtime.extras import needs_extra
from templum.runtime.service import BaseService

with needs_extra("clickhouse", "clickhouse_connect"):
    from clickhouse_connect import get_async_client
    from clickhouse_connect.driver.asyncclient import AsyncClient


class ClickHouseConfig(BaseModel):
    """Nested in the product's settings (``CLICKHOUSE: ClickHouseConfig``), it
    is read from its env (``CLICKHOUSE__DSN``)."""

    DSN: SecretStr = SecretStr("http://default@localhost:8123/default")
    """The HTTP port, not the native one; ``https://`` for TLS."""


class ClickHouseClient(BaseService):
    """The connections to ClickHouse, one client for the whole app."""

    def __init__(self, config: ClickHouseConfig) -> None:
        self._config = config
        self._async_client: AsyncClient | None = None

    async def init(self) -> None:
        dsn = self._config.DSN.get_secret_value()
        # It asks the server while being created. Times are read with a zone.
        self._async_client = await get_async_client(
            dsn=dsn, secure=dsn.startswith("https:"), tz_mode="aware"
        )

    async def dispose(self) -> None:
        if self._async_client is not None:
            await self._async_client.close()
            self._async_client = None

    @property
    def async_client(self) -> AsyncClient:
        """For what ``ClickHouseRepository`` does not do."""
        if self._async_client is None:
            raise RuntimeError(
                "ClickHouseClient is not initialized: register it in the setup"
            )
        return self._async_client
