import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

from templum.runtime.dependencies.base import BaseDependency

logger = logging.getLogger("templum.background_loop")


class BackgroundLoop(BaseDependency):
    """Calls ``function`` again and again in the background, from ``init`` to
    ``dispose``. An error is logged and the loop goes on after
    ``pause_after_error``.

    The function decides when to wait: it sleeps when there is nothing to do.
    With ``concurrency`` above 1 that many calls run side by side. ``dispose``
    cancels the calls in progress. For IO only: a long computation would stop
    every request of the process.
    """

    def __init__(
        self,
        function: Callable[[], Awaitable[None]],
        concurrency: int = 1,
        pause_after_error: timedelta = timedelta(seconds=1),
    ) -> None:
        self._function = function
        self._concurrency = concurrency
        self._pause_after_error = pause_after_error
        self._tasks: list[asyncio.Task[None]] = []

    async def init(self) -> None:
        if self._tasks:
            raise RuntimeError("the loop is already running")
        self._tasks = [
            asyncio.create_task(self._repeat()) for _ in range(self._concurrency)
        ]

    async def dispose(self) -> None:
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _repeat(self) -> None:
        while True:
            try:
                await self._function()
            except Exception:
                logger.exception("%s failed", self._function)
                await asyncio.sleep(self._pause_after_error.total_seconds())
            # A function that never waits must not hold up the event loop.
            await asyncio.sleep(0)
