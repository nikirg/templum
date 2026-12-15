from pydantic import BaseModel, Field


class UvicornConfig(BaseModel):
    """Options of ``serve uvicorn``. Nested in the product's settings
    (``UVICORN: UvicornConfig``), they are read from its env and ``.env``
    files (``UVICORN__PORT``); a flag of the command wins."""

    HOST: str = "127.0.0.1"
    PORT: int = Field(default=8000, ge=1, le=65535)
    WORKERS: int = Field(default=1, ge=1)
    RELOAD: bool = False
    PROXY_HEADERS: bool = True
    FORWARDED_ALLOW_IPS: str = "127.0.0.1"
    TIMEOUT_KEEP_ALIVE: int = Field(default=5, ge=1)


class GunicornConfig(BaseModel):
    """Options of ``serve gunicorn``, read as ``UvicornConfig`` is."""

    BIND: list[str] = Field(default_factory=lambda: ["127.0.0.1:8000"])
    WORKERS: int = Field(default=1, ge=1)
    TIMEOUT: int = Field(default=30, ge=0)
    GRACEFUL_TIMEOUT: int = Field(default=30, ge=0)
    KEEP_ALIVE: int = Field(default=5, ge=1)


class HypercornConfig(BaseModel):
    """Options of ``serve hypercorn``, read as ``UvicornConfig`` is."""

    BIND: list[str] = Field(default_factory=lambda: ["127.0.0.1:8000"])
    WORKERS: int = Field(default=1, ge=1)
    KEEP_ALIVE: int = Field(default=5, ge=1)
    GRACEFUL_TIMEOUT: int = Field(default=3, ge=0)
