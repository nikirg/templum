from opentelemetry.util.types import Attributes

from templum.runtime.runs.run import Run


def run_attributes(run: Run) -> Attributes:
    """What a span or a data point says about its run; ids only on spans, so
    metrics keep few series."""
    return {
        "templum.run.handler_class": run.handler_class,
        "templum.entity.name": run.entity_name,
        "templum.run.operation": str(run.operation),
    }
