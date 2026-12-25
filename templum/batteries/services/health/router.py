from templum.batteries.services.health.checks import HealthChecks
from templum.batteries.services.health.schemas import HealthReport
from templum.runtime.extras import needs_extra
from templum.runtime.http.dependencies import DependencyInjector

with needs_extra("web", "fastapi"):
    from fastapi import APIRouter, Depends, Response, status

health_router = APIRouter(prefix="/health", tags=["health"])
"""Probes for orchestrators and load balancers, open without authentication.
``/health/ready`` runs the ``HealthChecks`` registered in the setup."""


@health_router.get("/live")
async def live() -> dict[str, str]:
    """The process answers; restart it when it does not."""
    return {"status": "ok"}


@health_router.get(
    "/ready", responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthReport}}
)
async def ready(
    response: Response,
    checks: HealthChecks = Depends(DependencyInjector.provide(HealthChecks)),
) -> HealthReport:
    """Everything the api needs works; send it no traffic while it does not."""
    report = await checks.run()
    if not report.healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
