import logging
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
import pytest_asyncio
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from opentelemetry.trace import StatusCode

from templum import (
    Author,
    DomainEntity,
    EntityHandler,
    EntityService,
    MemoryDatabase,
    MemoryRunOutputStore,
    Repository,
    RunContext,
    RunService,
    WriteOptions,
)
from templum.batteries.observability import QueueGauges, RunMetrics, RunTracer

USER = Author(user_id="u-1")


class Claim(DomainEntity):
    number: str


class CheckClaim(EntityHandler[Claim, None], on_created=True):
    def __init__(self, tracer_provider: TracerProvider) -> None:
        self.tracer = tracer_provider.get_tracer("payer-portal")

    async def run(self, entity_snapshot: Claim, context: RunContext) -> None:
        with self.tracer.start_as_current_span("payer portal request"):
            pass
        if entity_snapshot.number == "broken":
            raise ValueError("no such payer")


@pytest.fixture
def spans() -> InMemorySpanExporter:
    return InMemorySpanExporter()


@pytest.fixture
def tracer_provider(spans: InMemorySpanExporter) -> TracerProvider:
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(spans))
    return provider


@pytest.fixture
def metric_reader() -> InMemoryMetricReader:
    return InMemoryMetricReader()


@pytest_asyncio.fixture
async def claims(
    tracer_provider: TracerProvider, metric_reader: InMemoryMetricReader
) -> AsyncIterator[tuple[EntityService[Claim], RunService]]:
    database = MemoryDatabase()
    run_service = RunService(
        database,
        MemoryRunOutputStore(),
        poll_interval=timedelta(milliseconds=10),
        observers=[
            RunTracer(tracer_provider),
            RunMetrics(MeterProvider(metric_readers=[metric_reader])),
        ],
    )
    service = EntityService(Repository(Claim, database, run_service))
    service.register_handlers(background_handler=CheckClaim(tracer_provider))
    yield service, run_service
    await run_service.stop()


def points(reader: InMemoryMetricReader) -> dict[str, list[Any]]:
    data = reader.get_metrics_data()
    assert data is not None
    return {
        metric.name: list(metric.data.data_points)
        for resource in data.resource_metrics
        for scope in resource.scope_metrics
        for metric in scope.metrics
    }


@pytest.mark.asyncio
async def test_a_run_is_a_span_holding_the_spans_of_its_handler(
    claims: tuple[EntityService[Claim], RunService], spans: InMemorySpanExporter
) -> None:
    service, run_service = claims

    written = await service.create(Claim(number="A-1"), USER)
    await run_service.run_until_queue_empty()

    [run_span] = [
        span for span in spans.get_finished_spans() if span.name == "run CheckClaim"
    ]
    [client_span] = [
        span
        for span in spans.get_finished_spans()
        if span.name == "payer portal request"
    ]
    assert client_span.parent is not None
    assert client_span.parent.span_id == run_span.context.span_id
    assert run_span.attributes is not None
    assert run_span.attributes["templum.run.id"] == str(written.runs[0].id)
    assert run_span.attributes["templum.run.status"] == "done"
    assert run_span.status.status_code == StatusCode.UNSET


@pytest.mark.asyncio
async def test_a_failed_run_is_an_error_span_and_counted_by_status(
    claims: tuple[EntityService[Claim], RunService],
    spans: InMemorySpanExporter,
    metric_reader: InMemoryMetricReader,
    caplog: pytest.LogCaptureFixture,
) -> None:
    service, run_service = claims

    with caplog.at_level(logging.CRITICAL):
        await service.create(Claim(number="A-1"), USER)
        await service.create(Claim(number="broken"), USER)
        await run_service.run_until_queue_empty()

    statuses = {
        span.attributes["templum.run.status"]: span.status
        for span in spans.get_finished_spans()
        if span.attributes and "templum.run.status" in span.attributes
    }
    assert statuses["failed"].status_code == StatusCode.ERROR
    assert "no such payer" in (statuses["failed"].description or "")
    found = points(metric_reader)
    finished = {
        point.attributes["templum.run.status"]: point.value
        for point in found["templum.runs.finished"]
    }
    assert finished == {"done": 1, "failed": 1}
    assert sum(point.count for point in found["templum.run.duration"]) == 2


@pytest.mark.asyncio
async def test_queue_gauges_report_the_queue(
    claims: tuple[EntityService[Claim], RunService],
) -> None:
    service, run_service = claims
    reader = InMemoryMetricReader()
    gauges = QueueGauges(
        run_service, meter_provider=MeterProvider(metric_readers=[reader])
    )

    await service.create(
        Claim(number="A-1"), USER, WriteOptions(delay=timedelta(hours=1))
    )
    await service.create(Claim(number="A-2"), USER)
    await gauges.start()
    await gauges.stop()

    runs = {
        point.attributes["state"]: point.value
        for point in points(reader)["templum.queue.runs"]
    }
    assert runs == {"queued": 2, "due": 1, "running": 0, "sleeping": 0}
