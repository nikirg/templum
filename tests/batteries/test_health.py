from fastapi.testclient import TestClient

from templum import MemoryDatabase, MemoryRunOutputStore, RunService
from templum.batteries.health import (
    BaseHealthCheck,
    DatabaseHealthCheck,
    HealthChecks,
    KeyValueHealthCheck,
)
from templum.batteries.health.router import health_router
from templum.batteries.key_value import MemoryKeyValueStore
from templum.runtime.http import (
    DependencySetup,
    RunTracker,
    StaticTokenAuthenticator,
    TemplumAPI,
)


class BrokenSearch(BaseHealthCheck):
    name = "search"

    async def check(self) -> None:
        raise ConnectionError("search is down")


class HealthSetup(DependencySetup):
    INJECTABLE = (HealthChecks,)

    def __init__(self, extra_checks: list[BaseHealthCheck]) -> None:
        database = MemoryDatabase()
        self.run_service = RunService(database, MemoryRunOutputStore())
        self.run_tracker = RunTracker(self.run_service)
        self.authenticator = StaticTokenAuthenticator(None)
        self.health_checks = HealthChecks(
            [
                DatabaseHealthCheck(database),
                KeyValueHealthCheck(MemoryKeyValueStore()),
                *extra_checks,
            ]
        )


def test_ready_when_every_check_passes() -> None:
    with TestClient(TemplumAPI(lambda: HealthSetup([]), [health_router])) as client:
        live = client.get("/health/live")
        ready = client.get("/health/ready")

    assert live.status_code == 200
    assert ready.status_code == 200
    assert ready.json() == {
        "healthy": True,
        "checks": [
            {"name": "database", "healthy": True},
            {"name": "key_value", "healthy": True},
        ],
    }


def test_not_ready_while_a_check_fails() -> None:
    api = TemplumAPI(lambda: HealthSetup([BrokenSearch()]), [health_router])
    with TestClient(api) as client:
        ready = client.get("/health/ready")

    assert ready.status_code == 503
    assert ready.json()["healthy"] is False
    assert {"name": "search", "healthy": False} in ready.json()["checks"]
    assert "search is down" not in ready.text
