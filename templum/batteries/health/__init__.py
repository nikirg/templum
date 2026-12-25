"""Health probes: ``/health/live`` and ``/health/ready``.

The setup registers ``HealthChecks([PostgresHealthCheck(pool), ...])``; the
api lists ``health_router`` from ``templum.batteries.health.router`` (needs
the ``web`` extra). The checks are in ``templum.batteries.health.postgres``
and ``templum.batteries.health.redis``.
"""

from templum.batteries.health.base import BaseHealthCheck
from templum.batteries.health.checks import HealthChecks
from templum.batteries.health.schemas import HealthCheckResult, HealthReport

__all__ = ["BaseHealthCheck", "HealthCheckResult", "HealthChecks", "HealthReport"]
