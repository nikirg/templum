from pydantic import BaseModel, Field, SecretStr

from templum.runtime.extras import needs_extra
from templum.runtime.service import BaseService

with needs_extra("qdrant", "qdrant_client"):
    from qdrant_client import AsyncQdrantClient


class QdrantConfig(BaseModel):
    """Nested in the product's settings (``QDRANT: QdrantConfig``), it is read
    from its env (``QDRANT__URL``). ``PREFIX`` is put before the name of every
    collection, for several apps on one server. ``TIMEOUT``, in seconds, is how
    long an answer is waited for: a search of a large collection that is not in
    memory yet may take many."""

    URL: str = "http://localhost:6333"
    API_KEY: SecretStr | None = None
    PREFIX: str = ""
    TIMEOUT: int = Field(default=60, ge=1)


class QdrantClient(BaseService):
    """The connections to Qdrant, one client for the whole app."""

    def __init__(self, config: QdrantConfig) -> None:
        self.prefix = config.PREFIX
        self._config = config
        self._async_client: AsyncQdrantClient | None = None

    async def init(self) -> None:
        key = self._config.API_KEY
        client = AsyncQdrantClient(
            url=self._config.URL,
            api_key=key.get_secret_value() if key else None,
            timeout=self._config.TIMEOUT,
            check_compatibility=False,  # It asks the server while being created.
        )
        try:
            await client.info()
        except BaseException:
            await client.close()
            raise
        self._async_client = client

    async def dispose(self) -> None:
        if self._async_client is not None:
            await self._async_client.close()
            self._async_client = None

    @property
    def async_client(self) -> AsyncQdrantClient:
        """For what ``QdrantRepository`` does not do."""
        if self._async_client is None:
            raise RuntimeError(
                "QdrantClient is not initialized: register it in the setup"
            )
        return self._async_client
