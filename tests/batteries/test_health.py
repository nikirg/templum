import pytest
from fastapi.testclient import TestClient

from templum import DependencySetup
from templum.batteries.health import BaseHealthCheck, HealthChecks
from templum.batteries.health.postgres import PostgresHealthCheck
from templum.batteries.health.redis import RedisHealthCheck
from templum.batteries.health.router import health_router
from templum.batteries.postgres import PostgresPool
from templum.batteries.redis import RedisClient
from templum.runtime.http import TemplumAPI


class WorkingSearch(BaseHealthCheck):
    name = "search"

    async def check(self) -> None:
        pass


class BrokenSearch(BaseHealthCheck):
    name = "search"

    async def check(self) -> None:
        raise ConnectionError("search is down")


def api_with(check: BaseHealthCheck) -> TemplumAPI:
    class AppSetup(DependencySetup):
        def __init__(self) -> None:
            health_checks = HealthChecks([check])
            self.register(health_checks)

    return TemplumAPI(AppSetup, [health_router])


def test_ready_when_every_check_passes() -> None:
    with TestClient(api_with(WorkingSearch())) as client:
        assert client.get("/health/live").status_code == 200
        ready = client.get("/health/ready")

    assert ready.status_code == 200
    assert ready.json() == {
        "healthy": True,
        "checks": [{"name": "search", "healthy": True}],
    }


def test_not_ready_while_a_check_fails() -> None:
    with TestClient(api_with(BrokenSearch())) as client:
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
