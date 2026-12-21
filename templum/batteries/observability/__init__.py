"""Traces and metrics of runs over OpenTelemetry. Needs the
``opentelemetry`` extra (``templum[opentelemetry]``); the product sets up the
SDK and its exporters (OTLP, Prometheus) as for any OpenTelemetry app.

``RunService(..., observers=[RunTracer(), RunMetrics()])`` traces and counts
runs; ``QueueGauges(run_service)`` reports the queue. HTTP requests are traced
by OpenTelemetry's FastAPI instrumentation on ``api.fastapi``.
"""

from templum.batteries.observability.metrics import RunMetrics
from templum.batteries.observability.queue import QueueGauges
from templum.batteries.observability.tracing import RunTracer

__all__ = ["QueueGauges", "RunMetrics", "RunTracer"]
