import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from templum import DependencySetup
from templum.batteries.integrations.connections.postgres import PostgresPool
from templum.batteries.integrations.connections.qdrant import QdrantClient, QdrantConfig
from templum.batteries.integrations.connections.redis import RedisClient
from templum.batteries.services.health import BaseHealthCheck, HealthChecks
from templum.batteries.services.health.impl.postgres import PostgresHealthCheck
from templum.batteries.services.health.impl.qdrant import QdrantHealthCheck
from templum.batteries.services.health.impl.redis import RedisHealthCheck
from templum.batteries.services.health.router import health_router
from tests.apis import api_with


class WorkingSearch(BaseHealthCheck):
    name = "search"

    async def check(self) -> None:
        pass


class BrokenSearch(BaseHealthCheck):
    name = "search"

    async def check(self) -> None:
        raise ConnectionError("search is down")


def api_checking(check: BaseHealthCheck) -> FastAPI:
    class AppSetup(DependencySetup):
        def __init__(self) -> None:
            health_checks = HealthChecks([check])
            self.register(health_checks)

    return api_with(AppSetup(), health_router)


def test_ready_when_every_check_passes() -> None:
    with TestClient(api_checking(WorkingSearch())) as client:
        assert client.get("/health/live").status_code == 200
        ready = client.get("/health/ready")

    assert ready.status_code == 200
    assert ready.json() == {
        "healthy": True,
        "checks": [{"name": "search", "healthy": True}],
    }


def test_not_ready_while_a_check_fails() -> None:
    with TestClient(api_checking(BrokenSearch())) as client:
        assert client.get("/health/live").status_code == 200
        ready = client.get("/health/ready")

    assert ready.status_code == 503
    assert ready.json()["checks"] == [{"name": "search", "healthy": False}]
    assert "search is down" not in ready.text


@pytest.mark.asyncio
async def test_postgres_and_redis_are_checked(
    pool: PostgresPool, redis_client: RedisClient
) -> None:
    checks = HealthChecks([PostgresHealthCheck(pool), RedisHealthCheck(redis_client)])
    assert (await checks.run()).healthy

    await pool.dispose()
    report = await checks.run()
    assert [(check.name, check.healthy) for check in report.checks] == [
        ("postgres", False),
        ("redis", True),
    ]


@pytest.mark.asyncio
async def test_qdrant_is_checked(qdrant_url: str) -> None:
    client = QdrantClient(QdrantConfig(URL=qdrant_url))
    checks = HealthChecks([QdrantHealthCheck(client)])
    await client.init()
    assert (await checks.run()).healthy

    await client.dispose()
    assert not (await checks.run()).healthy
