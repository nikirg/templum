from templum import DependencySetup

from app.config import Config


class AppSetup(DependencySetup):
    """Creates everything the app is made of, then registers it."""

    def __init__(self, config: Config) -> None:
        pass
