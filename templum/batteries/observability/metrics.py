from contextlib import AbstractContextManager, nullcontext

from opentelemetry import metrics
from opentelemetry.metrics import MeterProvider

from templum.batteries.observability.attributes import run_attributes
from templum.runtime.runs.observers.base import BaseRunObserver
from templum.runtime.runs.run import Run


class RunMetrics(BaseRunObserver):
    """``templum.runs.finished``: runs finished, by handler, entity, operation
    and status; ``templum.run.duration``: seconds from start to finish."""

    def __init__(self, meter_provider: MeterProvider | None = None) -> None:
        meter = metrics.get_meter("templum", meter_provider=meter_provider)
        self._finished = meter.create_counter(
            "templum.runs.finished", unit="{run}", description="Runs finished"
        )
        self._duration = meter.create_histogram(
            "templum.run.duration", unit="s", description="Run duration"
        )

    def execution(self, run: Run) -> AbstractContextManager[None]:
        return nullcontext()

    def finished(self, run: Run) -> None:
        attributes = {
            **(run_attributes(run) or {}),
            "templum.run.status": str(run.status),
        }
        self._finished.add(1, attributes)
        if run.started_at is not None and run.finished_at is not None:
            seconds = (run.finished_at - run.started_at).total_seconds()
            self._duration.record(seconds, attributes)
