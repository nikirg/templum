import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import NamedTuple
from uuid import UUID

from pydantic import BaseModel


class RunLabels(NamedTuple):
    run_id: UUID
    handler_class: str


current_run_labels: ContextVar[RunLabels | None] = ContextVar(
    "templum_current_run_labels", default=None
)


@contextmanager
def run_labels(run_id: UUID, handler_class: str) -> Iterator[None]:
    """Label everything logged inside with the run, including logs of the
    clients and services the handler calls."""
    token = current_run_labels.set(RunLabels(run_id, handler_class))
    try:
        yield
    finally:
        current_run_labels.reset(token)


class RunLogFilter(logging.Filter):
    """Adds ``run_id`` and ``handler_class`` to every log record (``None``
    outside a run), for formatters and structured log handlers.

    Attach it to the log handlers of the app:
    ``handler.addFilter(RunLogFilter())``.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        labels = current_run_labels.get()
        record.run_id = str(labels.run_id) if labels is not None else None
        record.handler_class = labels.handler_class if labels is not None else None
        return True


def configure_run_logging() -> None:
    """Log to stderr at INFO; records logged inside a run carry its id and
    handler."""
    handler = logging.StreamHandler()
    handler.addFilter(RunLogFilter())
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s "
            "[run=%(run_id)s %(handler_class)s] %(message)s"
        )
    )
    logging.basicConfig(level=logging.INFO, handlers=[handler])


class QueueMetrics(BaseModel):
    """The state of the run queue at one moment, for metrics exporters."""

    queued: int
    due: int
    running: int
    sleeping: int
    running_by_handler: dict[str, int]
    oldest_due_seconds: float | None
