from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager

from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode, TracerProvider

from templum.batteries.observability.attributes import run_attributes
from templum.runtime.runs.observers.base import BaseRunObserver
from templum.runtime.runs.run import Run, RunStatus


class RunTracer(BaseRunObserver):
    """A span per run, current while its handler runs, so the spans of the
    clients the handler calls are its children. The span ends with the run's
    status; a failed run marks it as an error."""

    def __init__(self, tracer_provider: TracerProvider | None = None) -> None:
        self._tracer = trace.get_tracer("templum", tracer_provider=tracer_provider)

    def execution(self, run: Run) -> AbstractContextManager[None]:
        return self._span(run)

    def finished(self, run: Run) -> None:
        span = trace.get_current_span()
        span.set_attribute("templum.run.status", str(run.status))
        if run.status == RunStatus.FAILED:
            span.set_status(Status(StatusCode.ERROR, run.error))

    @contextmanager
    def _span(self, run: Run) -> Iterator[None]:
        with self._tracer.start_as_current_span(
            f"run {run.handler_class}",
            kind=SpanKind.CONSUMER,
            attributes={
                **(run_attributes(run) or {}),
                "templum.run.id": str(run.id),
                "templum.entity.id": str(run.entity_id),
                "templum.run.attempt": run.attempts,
            },
        ):
            yield
