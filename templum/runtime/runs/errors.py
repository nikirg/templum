class RunSkipped(Exception):
    """Raised by a handler whose preconditions do not hold: the run ends
    ``skipped`` with the reason, not ``failed``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class RunCancelled(Exception):
    """Raised inside a run once its cancel was requested: the run ends
    ``cancelled``. ``RunContext`` raises it from ``raise_if_cancel_requested``
    and ``sleep_until``."""


class RunNotFound(Exception):
    """No run has this id: the api answers 404."""


class RunNotRetryable(Exception):
    """Only a failed, cancelled or expired run can be retried: the api answers
    409."""
