"""Health probes: ``/health/live`` and ``/health/ready``.

The setup creates ``HealthChecks([DatabaseHealthCheck(database), ...])`` and
lists ``HealthChecks`` in ``INJECTABLE``; the product lists
``health_router`` (from ``templum.batteries.health.router``, needs the
``web`` extra) in its routers.
"""

from templum.batteries.health.base import BaseHealthCheck
from templum.batteries.health.checks import HealthChecks
from templum.batteries.health.database import DatabaseHealthCheck
from templum.batteries.health.key_value import KeyValueHealthCheck
from templum.batteries.health.schemas import HealthCheckResult, HealthReport

__all__ = [
    "BaseHealthCheck",
    "DatabaseHealthCheck",
    "HealthCheckResult",
    "HealthChecks",
    "HealthReport",
    "KeyValueHealthCheck",
]
