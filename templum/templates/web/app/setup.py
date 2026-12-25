from templum import DependencySetup
from templum.batteries.services.health import HealthChecks

from app.config import Config


class AppSetup(DependencySetup):
    """Creates everything the app is made of, then registers it."""

    def __init__(self, config: Config) -> None:
        health_checks = HealthChecks([])

        self.register(health_checks)
