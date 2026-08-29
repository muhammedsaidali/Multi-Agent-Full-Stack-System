"""Process-local production observability wiring with resettable test access."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from packages.observability.metrics import InMemoryMetricsSink
from packages.observability.tracing import (
    CompositeSpanSink,
    StructuredLoggingSpanSink,
    Tracer,
)


@dataclass(frozen=True, slots=True)
class ObservabilityRuntime:
    """Shared structured trace exporter and low-cardinality metric sink."""

    tracer: Tracer
    metrics: InMemoryMetricsSink


@lru_cache(maxsize=1)
def get_observability_runtime() -> ObservabilityRuntime:
    """Return the process-wide production instrumentation boundary."""

    metrics = InMemoryMetricsSink()
    tracer = Tracer(CompositeSpanSink(StructuredLoggingSpanSink(), metrics))
    return ObservabilityRuntime(tracer=tracer, metrics=metrics)
