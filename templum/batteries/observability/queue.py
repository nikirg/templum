import asyncio
import logging
from collections.abc import Iterable
from contextlib import suppress
from datetime import timedelta

from opentelemetry import metrics
from opentelemetry.metrics import CallbackOptions, MeterProvider, Observation

from templum.runtime.runs.metrics import QueueMetrics
from templum.runtime.runs.service import RunService

logger = logging.getLogger("templum.observability")


class QueueGauges:
    """The run queue as gauges: ``templum.queue.runs`` by ``state`` (queued,
    due, running, sleeping), ``templum.queue.running`` by handler and
    ``templum.queue.oldest_due_age`` in seconds.

    The state is read from the database every ``interval``, since reading it
    scans the queue, and reported on collection. It is the queue of every
    replica, so each replica reports the same numbers: aggregate them with
    ``max``, not ``sum``. Started in the setup's ``init``, stopped in its
    ``dispose``.
    """

    def __init__(
        self,
        run_service: RunService,
        *,
        interval: timedelta = timedelta(seconds=15),
        meter_provider: MeterProvider | None = None,
    ) -> None:
        self._run_service = run_service
        self._interval = interval
        self._latest: QueueMetrics | None = None
        self._refresher: asyncio.Task[None] | None = None
        meter = metrics.get_meter("templum", meter_provider=meter_provider)
        meter.create_observable_gauge(
            "templum.queue.runs", [self._observe_runs], unit="{run}"
        )
        meter.create_observable_gauge(
            "templum.queue.running", [self._observe_running], unit="{run}"
        )
        meter.create_observable_gauge(
            "templum.queue.oldest_due_age", [self._observe_oldest_due], unit="s"
        )

    async def start(self) -> None:
        await self.refresh()
        self._refresher = asyncio.create_task(self._refresh_forever())

    async def stop(self) -> None:
        if self._refresher is not None:
            self._refresher.cancel()
            with suppress(asyncio.CancelledError):
                await self._refresher
            self._refresher = None

    async def refresh(self) -> None:
        self._latest = await self._run_service.queue_metrics()

    async def _refresh_forever(self) -> None:
        while True:
            await asyncio.sleep(self._interval.total_seconds())
            try:
                await self.refresh()
            except Exception:
                logger.exception("reading the run queue failed")

    def _observe_runs(self, options: CallbackOptions) -> Iterable[Observation]:
        if (latest := self._latest) is None:
            return []
        return [
            Observation(latest.queued, {"state": "queued"}),
            Observation(latest.due, {"state": "due"}),
            Observation(latest.running, {"state": "running"}),
            Observation(latest.sleeping, {"state": "sleeping"}),
        ]

    def _observe_running(self, options: CallbackOptions) -> Iterable[Observation]:
        if (latest := self._latest) is None:
            return []
        return [
            Observation(count, {"templum.run.handler_class": handler_class})
            for handler_class, count in latest.running_by_handler.items()
        ]

    def _observe_oldest_due(self, options: CallbackOptions) -> Iterable[Observation]:
        if self._latest is None or self._latest.oldest_due_seconds is None:
            return []
        return [Observation(self._latest.oldest_due_seconds)]
