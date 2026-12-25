import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import BaseModel, ConfigDict, SecretStr
from redis.exceptions import ConnectionError as RedisConnectionError

from templum import LockBusy
from templum.batteries.integrations.connections.redis import RedisClient, RedisConfig
from templum.batteries.integrations.key_value.impl.redis import RedisKeyValueStore
from templum.batteries.integrations.locks.impl.redis import RedisLocks

MINUTE = timedelta(minutes=1)


class Document(BaseModel):
    model_config = ConfigDict(title="templum test document")

    title: str
    read_at: datetime


class Draft(Document):
    model_config = ConfigDict(title="templum test draft")


class DocumentCache(RedisKeyValueStore[Document]): ...


@pytest.mark.asyncio
async def test_values_are_kept_apart_by_model(redis_client: RedisClient) -> None:
    documents, drafts = (
        DocumentCache(redis_client),
        RedisKeyValueStore(redis_client, Draft),
    )
    key = uuid4().hex
    document = Document(title="a", read_at=datetime.now(UTC))

    await documents.put(key, document, ttl=MINUTE)

    assert await documents.get(key) == document
    assert await redis_client.redis.exists(f"templum_test_documents:{key}")
    assert await drafts.get(key) is None
    await documents.delete(key)
    assert await documents.get(key) is None


@pytest.mark.asyncio
async def test_value_expires(redis_client: RedisClient) -> None:
    cache = DocumentCache(redis_client)
    key = uuid4().hex

    await cache.put(
        key,
        Document(title="a", read_at=datetime.now(UTC)),
        ttl=timedelta(milliseconds=1100),
    )
    assert await cache.get(key) is not None
    # kvrocks counts expiry in whole seconds.
    await asyncio.sleep(2.2)
    assert await cache.get(key) is None


@pytest.mark.asyncio
async def test_lock_is_held_by_one_and_freed_also_after_an_error(
    redis_client: RedisClient,
) -> None:
    locks = RedisLocks(redis_client)
    name = f"templum_test_{uuid4().hex}"

    with pytest.raises(OSError):
        async with locks.hold(name, ttl=MINUTE):
            with pytest.raises(LockBusy, match=name):
                async with locks.hold(name, ttl=MINUTE):
                    pass
            raise OSError

    async with locks.hold(name, ttl=MINUTE):
        pass


@pytest.mark.asyncio
async def test_expired_lock_is_reported_and_not_taken_from_the_next_holder(
    redis_client: RedisClient, caplog: pytest.LogCaptureFixture
) -> None:
    locks = RedisLocks(redis_client)
    name = f"templum_test_{uuid4().hex}"
    second = locks.hold(name, ttl=MINUTE)

    async with locks.hold(name, ttl=timedelta(seconds=1)):
        await asyncio.sleep(2.2)
        await second.__aenter__()

    assert "ttl is too short" in caplog.text
    with pytest.raises(LockBusy):
        async with locks.hold(name, ttl=MINUTE):
            pass
    await second.__aexit__(None, None, None)


@pytest.mark.asyncio
async def test_unreachable_redis_fails_the_start() -> None:
    client = RedisClient(RedisConfig(URL=SecretStr("redis://127.0.0.1:1/0")))

    with pytest.raises(RedisConnectionError):
        await client.init()
    with pytest.raises(RuntimeError, match="register it in the setup"):
        _ = client.redis


def test_store_without_a_model_is_refused() -> None:
    client = RedisClient(RedisConfig(URL=SecretStr("redis://127.0.0.1:1/0")))

    with pytest.raises(TypeError, match="must name its model"):
        RedisKeyValueStore(client)
