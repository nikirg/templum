import asyncio
import logging
from datetime import timedelta

from templum.batteries.services.health.base import BaseHealthCheck
from templum.batteries.services.health.schemas import HealthCheckResult, HealthReport
from templum.runtime.service import BaseService

logger = logging.getLogger("templum.health")


class HealthChecks(BaseService):
    """The checks of the api's readiness, run all at once; a check that takes
    longer than ``timeout`` failed. Why a check failed goes to the log, not
    to the report: the report is open to anyone."""

    def __init__(
        self, checks: list[BaseHealthCheck], timeout: timedelta = timedelta(seconds=2)
    ) -> None:
        self._checks = checks
        self._timeout = timeout

    async def run(self) -> HealthReport:
        results = await asyncio.gather(*(self._run(check) for check in self._checks))
        return HealthReport(healthy=all(r.healthy for r in results), checks=results)

    async def _run(self, check: BaseHealthCheck) -> HealthCheckResult:
        try:
            async with asyncio.timeout(self._timeout.total_seconds()):
                await check.check()
        except Exception:
            logger.exception("health check %s failed", check.name)
            return HealthCheckResult(name=check.name, healthy=False)
        return HealthCheckResult(name=check.name, healthy=True)
