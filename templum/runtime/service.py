class BaseService:
    """What a ``DependencySetup`` creates, starts and stops. ``__init__`` only
    takes what it needs and starts nothing; what has to be started and stopped
    goes to ``init`` and ``dispose``. Without it neither is written."""

    async def init(self) -> None:
        pass

    async def dispose(self) -> None:
        pass
