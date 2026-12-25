import os
from collections.abc import AsyncGenerator, Iterator
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio
from clickhouse_connect import get_client
from pydantic import SecretStr

from templum.batteries.integrations.connections.postgres import (
    PostgresConfig,
    PostgresPool,
)
from templum.batteries.integrations.connections.redis import RedisClient, RedisConfig


@pytest_asyncio.fixture
async def pool() -> AsyncGenerator[PostgresPool]:
    """A pool in an empty schema of its own. ``TEMPLUM_TEST_POSTGRES_DSN`` is
    ``postgresql://user:password@host:port/database``."""
    dsn = os.environ.get("TEMPLUM_TEST_POSTGRES_DSN")
    if dsn is None:
        pytest.skip("TEMPLUM_TEST_POSTGRES_DSN is not set")
    schema = f"test_{uuid4().hex}"
    admin = await asyncpg.connect(dsn)
    await admin.execute(f"CREATE SCHEMA {schema}")
    pool = PostgresPool(PostgresConfig(DSN=SecretStr(f"{dsn}?search_path={schema}")))
    try:
        await pool.init()
        yield pool
    finally:
        await pool.dispose()
        await admin.execute(f"DROP SCHEMA {schema} CASCADE")
        await admin.close()


@pytest_asyncio.fixture
async def redis_client() -> AsyncGenerator[RedisClient]:
    """``TEMPLUM_TEST_REDIS_URL`` is a url as in ``RedisConfig``. Tests use
    keys of their own and leave the rest of the database alone."""
    url = os.environ.get("TEMPLUM_TEST_REDIS_URL")
    if url is None:
        pytest.skip("TEMPLUM_TEST_REDIS_URL is not set")
    client = RedisClient(RedisConfig(URL=SecretStr(url)))
    await client.init()
    yield client
    await client.dispose()


@pytest.fixture
def qdrant_url() -> str:
    """Tests make collections of their own and delete them."""
    url = os.environ.get("TEMPLUM_TEST_QDRANT_URL")
    if url is None:
        pytest.skip("TEMPLUM_TEST_QDRANT_URL is not set")
    return url


@pytest.fixture
def clickhouse_dsn() -> Iterator[str]:
    """Of an empty database of its own. ``TEMPLUM_TEST_CLICKHOUSE_DSN`` is
    ``http://user:password@host:port``."""
    server = os.environ.get("TEMPLUM_TEST_CLICKHOUSE_DSN")
    if server is None:
        pytest.skip("TEMPLUM_TEST_CLICKHOUSE_DSN is not set")
    name = f"test_{uuid4().hex}"
    with get_client(dsn=server) as admin:
        admin.command(f"CREATE DATABASE {name}")
        yield f"{server}/{name}"
        admin.command(f"DROP DATABASE {name}")
