from pydantic import BaseModel


class HealthCheckResult(BaseModel):
    name: str
    healthy: bool


class HealthReport(BaseModel):
    healthy: bool
    checks: list[HealthCheckResult]
