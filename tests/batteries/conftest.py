import os
from collections.abc import AsyncGenerator
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio
from pydantic import SecretStr

from templum.batteries.postgres import PostgresConfig, PostgresPool
from templum.batteries.redis import RedisClient, RedisConfig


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
