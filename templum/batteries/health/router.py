from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from templum.batteries.health.checks import HealthChecks
from templum.batteries.health.schemas import HealthReport
from templum.runtime.http.dependencies import DependencyInjector

Checks = Annotated[HealthChecks, Depends(DependencyInjector.provide(HealthChecks))]

health_router = APIRouter(prefix="/health", tags=["health"])
"""Probes for orchestrators and load balancers, open without authentication.
``/health/ready`` runs the setup's ``HealthChecks`` (list it in
``INJECTABLE``)."""


@health_router.get("/live")
async def live() -> dict[str, str]:
    """The process answers; restart it when it does not."""
    return {"status": "ok"}


@health_router.get(
    "/ready", responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthReport}}
)
async def ready(checks: Checks, response: Response) -> HealthReport:
    """Everything the api needs works; send it no traffic while it does not."""
    report = await checks.run()
    if not report.healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
