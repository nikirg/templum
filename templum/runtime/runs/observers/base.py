from abc import ABC, abstractmethod
from contextlib import AbstractContextManager

from templum.runtime.runs.run import Run


class BaseRunObserver(ABC):
    """Sees every run this replica executes, for traces and metrics.

    ``execution`` wraps the call of the handler, so what the handler does
    (logs, calls of clients) happens inside it; ``finished`` is called inside
    it too, with the run as it ended. A run interrupted by the replica
    stopping leaves ``execution`` with ``asyncio.CancelledError`` and is never
    ``finished``; a transactional handler that rejects the write leaves it
    with its error.
    """

    @abstractmethod
    def execution(self, run: Run) -> AbstractContextManager[None]: ...

    @abstractmethod
    def finished(self, run: Run) -> None: ...
