class BaseDependency:
    """Anything a ``DependencySetup`` holds: a service, a connection pool, a
    client. ``__init__`` only takes what it needs and starts nothing; what has
    to be started and stopped goes to ``init`` and ``dispose``."""

    async def init(self) -> None:
        pass

    async def dispose(self) -> None:
        pass
