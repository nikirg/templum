"""Health probes: ``/health/live`` and ``/health/ready``.

The setup registers ``HealthChecks([PostgresHealthCheck(pool), ...])``; the
api lists ``health_router`` from ``templum.batteries.services.health.router`` (needs
the ``web`` extra). The checks are in ``templum.batteries.services.health.impl.postgres``
and ``templum.batteries.services.health.impl.redis``.
"""

from templum.batteries.services.health.base import BaseHealthCheck
from templum.batteries.services.health.checks import HealthChecks
from templum.batteries.services.health.schemas import HealthCheckResult, HealthReport

__all__ = ["BaseHealthCheck", "HealthCheckResult", "HealthChecks", "HealthReport"]
