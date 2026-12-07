from templum import MemoryDatabase, MemoryRunOutputStore, RunService
from templum.runtime.http import DependencySetup, RunTracker, StaticTokenAuthenticator

from app.config import Config


class LocalSetup(DependencySetup):
    INJECTABLE = ()

    def __init__(self, config: Config) -> None:
        database = MemoryDatabase()
        self.run_service = RunService(database, MemoryRunOutputStore())
        self.run_tracker = RunTracker(self.run_service)
        self.authenticator = StaticTokenAuthenticator(config.APP_AUTH_TOKEN)
