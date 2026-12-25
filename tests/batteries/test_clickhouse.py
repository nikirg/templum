from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta, timezone
from enum import StrEnum
from typing import Final

import pytest
import pytest_asyncio
from pydantic import BaseModel, SecretStr

from templum.batteries.integrations.analytics_repositories.impl.clickhouse import (
    ClickHouseRepository,
)
from templum.batteries.integrations.connections.clickhouse import (
    ClickHouseClient,
    ClickHouseConfig,
)
from templum.batteries.services.health import HealthChecks
from templum.batteries.services.health.impl.clickhouse import ClickHouseHealthCheck

NOON = datetime(2026, 5, 1, 12, tzinfo=UTC)
TABLE = """
    CREATE TABLE model_calls (
        called_at DateTime64(3, 'UTC'),
        model LowCardinality(String),
        purpose String,
        tokens UInt32,
        price Nullable(Float64)
    ) ENGINE = MergeTree ORDER BY (model, called_at)
"""


class Purpose(StrEnum):
    CHAT = "chat"
    SEARCH = "search"


class ModelCall(BaseModel):
    called_at: datetime
    model: str
    purpose: Purpose = Purpose.CHAT
    tokens: int
    price: float | None = None


class TokensOfDay(BaseModel):
    day: date
    tokens: int


class ModelCallRepository(ClickHouseRepository[ModelCall]):
    _TOKENS_BY_DAY: Final = """
        SELECT toDate(called_at) AS day, sum(tokens) AS tokens
        FROM model_calls
        WHERE called_at >= {since:DateTime} AND model IN {models:Array(String)}
        GROUP BY day ORDER BY day
    """
    _OF_MODEL: Final = "SELECT * FROM model_calls WHERE model = {model:String}"

    async def count_tokens_by_day(
        self, since: datetime, *models: str
    ) -> list[TokensOfDay]:
        return await self._fetch_as(
            TokensOfDay, self._TOKENS_BY_DAY, since=since, models=list(models)
        )

    async def list_of_model(self, model: str) -> list[ModelCall]:
        return await self._fetch(self._OF_MODEL, model=model)


@pytest_asyncio.fixture
async def client(clickhouse_dsn: str) -> AsyncIterator[ClickHouseClient]:
    client = ClickHouseClient(ClickHouseConfig(DSN=SecretStr(clickhouse_dsn)))
    await client.init()
    await client.async_client.command(TABLE)
    yield client
    await client.dispose()


@pytest.mark.asyncio
async def test_what_is_added_comes_back_the_same(client: ClickHouseClient) -> None:
    calls = ModelCallRepository(client)
    moscow = timezone(timedelta(hours=3))
    exact = NOON.astimezone(moscow) + timedelta(milliseconds=250)
    sent = ModelCall(called_at=exact, model="a", purpose=Purpose.SEARCH, tokens=5)

    await calls.add_many([])
    await calls.add_many([sent, ModelCall(called_at=NOON, model="b", tokens=1)])

    assert await calls.list_of_model("a") == [sent]
    assert await calls.list_of_model("a' OR 1 = 1 --") == []


@pytest.mark.asyncio
async def test_a_report_has_a_model_of_its_own(client: ClickHouseClient) -> None:
    calls = ModelCallRepository(client)
    without_class = ClickHouseRepository(client, ModelCall)
    moments = [NOON - timedelta(days=9), NOON, NOON, NOON + timedelta(days=1)]
    await without_class.add_many(
        [ModelCall(called_at=moment, model="a", tokens=10) for moment in moments]
    )
    await calls.add_many([ModelCall(called_at=NOON, model="other", tokens=99)])

    # The same moment, told in the zone of somebody else.
    since = NOON.astimezone(timezone(timedelta(hours=-7)))
    found = await calls.count_tokens_by_day(since, "a", "b")

    assert found == [
        TokensOfDay(day=date(2026, 5, 1), tokens=20),
        TokensOfDay(day=date(2026, 5, 2), tokens=10),
    ]


@pytest.mark.asyncio
async def test_a_time_without_a_zone_is_refused(client: ClickHouseClient) -> None:
    calls = ModelCallRepository(client)
    naive = datetime(2026, 5, 1, 12)

    with pytest.raises(ValueError, match="called_at has no time zone"):
        await calls.add_many([ModelCall(called_at=naive, model="a", tokens=1)])
    with pytest.raises(ValueError, match="since has no time zone"):
        await calls.count_tokens_by_day(naive, "a")


@pytest.mark.asyncio
async def test_clickhouse_is_checked(client: ClickHouseClient) -> None:
    checks = HealthChecks([ClickHouseHealthCheck(client)])
    assert (await checks.run()).healthy

    await client.dispose()
    assert not (await checks.run()).healthy


def test_a_client_that_is_not_registered_says_so() -> None:
    with pytest.raises(RuntimeError, match="register it in the setup"):
        _ = ClickHouseClient(ClickHouseConfig()).async_client
