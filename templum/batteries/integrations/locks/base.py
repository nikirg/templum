from abc import ABC, abstractmethod
from contextlib import AbstractAsyncContextManager
from datetime import timedelta


class BaseLocks(ABC):
    @abstractmethod
    def hold(self, name: str, ttl: timedelta) -> AbstractAsyncContextManager[object]:
        """Hold the lock inside ``async with``; raises ``LockBusy`` at once
        when it is held already. After ``ttl`` the lock is free again even if
        the work goes on, so ``ttl`` must be longer than the work."""
