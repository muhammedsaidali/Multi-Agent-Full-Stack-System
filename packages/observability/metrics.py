"""Thread-safe latency, usage, resource, and performance-gate metrics."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from threading import Lock

from packages.observability.tracing import SpanStatus, TraceSpan


@dataclass(frozen=True, slots=True)
class OperationMetrics:
    """Bounded aggregate for one stable traced operation name."""

    count: int
    succeeded: int
    failed: int
    p50_ms: float
    p95_ms: float
    maximum_ms: float
    input_tokens_estimated: int
    output_tokens_estimated: int

    def to_dict(self) -> dict[str, int | float]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ResourceMetrics:
    """Latest and peak process resource observations supplied by the runtime."""

    sample_count: int
    latest_cpu_percent: float
    peak_cpu_percent: float
    latest_rss_bytes: int
    peak_rss_bytes: int

    def to_dict(self) -> dict[str, int | float]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class MetricsSnapshot:
    """Immutable metrics view safe to serialize as an evaluation artifact."""

    operations: dict[str, OperationMetrics]
    resources: ResourceMetrics

    def to_dict(self) -> dict[str, object]:
        return {
            "operations": {
                name: metrics.to_dict() for name, metrics in sorted(self.operations.items())
            },
            "resources": self.resources.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class PerformanceThresholds:
    """Initial Phase 15 latency and controlled-load acceptance targets."""

    non_model_api_p95_ms: float = 300.0
    retrieval_p95_ms: float = 1_500.0
    first_token_p95_ms: float = 8_000.0
    minimum_load_success_rate: float = 0.99
    maximum_cross_user_leakage: int = 0


DEFAULT_PERFORMANCE_THRESHOLDS = PerformanceThresholds()


@dataclass(frozen=True, slots=True)
class PerformanceReport:
    """Machine-readable result of the initial performance gate."""

    passed: bool
    load_success_rate: float
    cross_user_leakage: int
    failures: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "passed": self.passed,
            "load_success_rate": self.load_success_rate,
            "cross_user_leakage": self.cross_user_leakage,
            "failures": list(self.failures),
        }


class InMemoryMetricsSink:
    """Aggregate completed spans without retaining request or tenant dimensions."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._durations: dict[str, list[float]] = {}
        self._succeeded: dict[str, int] = {}
        self._failed: dict[str, int] = {}
        self._input_tokens: dict[str, int] = {}
        self._output_tokens: dict[str, int] = {}
        self._resources: list[tuple[float, int]] = []

    def record(self, span: TraceSpan) -> None:
        """Consume one redacted span using its stable low-cardinality name only."""

        input_tokens = _non_negative_int(span.attributes.get("input_tokens_estimated", 0))
        output_tokens = _non_negative_int(span.attributes.get("output_tokens_estimated", 0))
        with self._lock:
            self._durations.setdefault(span.name, []).append(span.duration_ms)
            target = self._succeeded if span.status is SpanStatus.OK else self._failed
            target[span.name] = target.get(span.name, 0) + 1
            self._input_tokens[span.name] = self._input_tokens.get(span.name, 0) + input_tokens
            self._output_tokens[span.name] = self._output_tokens.get(span.name, 0) + output_tokens

    def record_resources(self, *, cpu_percent: float, rss_bytes: int) -> None:
        """Record a runtime-supplied process sample with strict numeric bounds."""

        if not math.isfinite(cpu_percent) or cpu_percent < 0:
            raise ValueError("cpu_percent must be finite and non-negative")
        if rss_bytes < 0:
            raise ValueError("rss_bytes must be non-negative")
        with self._lock:
            self._resources.append((cpu_percent, rss_bytes))

    def snapshot(self) -> MetricsSnapshot:
        """Return a consistent aggregate while concurrent spans may continue."""

        with self._lock:
            operations = {
                name: OperationMetrics(
                    count=len(durations),
                    succeeded=self._succeeded.get(name, 0),
                    failed=self._failed.get(name, 0),
                    p50_ms=_percentile(durations, 0.50),
                    p95_ms=_percentile(durations, 0.95),
                    maximum_ms=max(durations),
                    input_tokens_estimated=self._input_tokens.get(name, 0),
                    output_tokens_estimated=self._output_tokens.get(name, 0),
                )
                for name, durations in self._durations.items()
            }
            resources = tuple(self._resources)
        return MetricsSnapshot(
            operations=operations,
            resources=ResourceMetrics(
                sample_count=len(resources),
                latest_cpu_percent=resources[-1][0] if resources else 0.0,
                peak_cpu_percent=max((sample[0] for sample in resources), default=0.0),
                latest_rss_bytes=resources[-1][1] if resources else 0,
                peak_rss_bytes=max((sample[1] for sample in resources), default=0),
            ),
        )


def evaluate_performance(
    snapshot: MetricsSnapshot,
    *,
    total_requests: int,
    successful_requests: int,
    cross_user_leakage: int,
    thresholds: PerformanceThresholds = DEFAULT_PERFORMANCE_THRESHOLDS,
) -> PerformanceReport:
    """Enforce latency, first-token, controlled-load, and isolation gates."""

    if total_requests <= 0:
        raise ValueError("total_requests must be positive")
    if not 0 <= successful_requests <= total_requests:
        raise ValueError("successful_requests must be within total_requests")
    if cross_user_leakage < 0:
        raise ValueError("cross_user_leakage must be non-negative")
    success_rate = successful_requests / total_requests
    failures: list[str] = []
    _require_latency(failures, snapshot, "api.non_model", thresholds.non_model_api_p95_ms)
    _require_latency(failures, snapshot, "retrieval.hybrid", thresholds.retrieval_p95_ms)
    _require_latency(failures, snapshot, "generation.first_token", thresholds.first_token_p95_ms)
    if success_rate < thresholds.minimum_load_success_rate:
        failures.append(
            f"load_success_rate {success_rate:.4f} is below "
            f"{thresholds.minimum_load_success_rate:.4f}"
        )
    if cross_user_leakage > thresholds.maximum_cross_user_leakage:
        failures.append(
            f"cross_user_leakage {cross_user_leakage} exceeds "
            f"{thresholds.maximum_cross_user_leakage}"
        )
    return PerformanceReport(
        passed=not failures,
        load_success_rate=success_rate,
        cross_user_leakage=cross_user_leakage,
        failures=tuple(failures),
    )


def _percentile(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(quantile * len(ordered)) - 1)
    return ordered[index]


def _non_negative_int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _require_latency(
    failures: list[str], snapshot: MetricsSnapshot, operation: str, limit_ms: float
) -> None:
    metrics = snapshot.operations.get(operation)
    if metrics is None:
        failures.append(f"required latency metric is missing: {operation}")
    elif metrics.p95_ms >= limit_ms:
        failures.append(f"{operation} p95 {metrics.p95_ms:.2f} ms must be below {limit_ms:.2f} ms")
