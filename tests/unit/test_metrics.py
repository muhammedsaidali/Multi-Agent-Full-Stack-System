"""Phase 15 latency, resource, load, and isolation metric verification."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from packages.observability import (
    CompositeSpanSink,
    InMemoryMetricsSink,
    InMemorySpanSink,
    PerformanceThresholds,
    Tracer,
    evaluate_performance,
)


def test_span_metrics_aggregate_latency_usage_failures_and_resources() -> None:
    metrics = InMemoryMetricsSink()
    tracer = Tracer(metrics)

    for input_tokens, output_tokens in ((10, 4), (20, 8), (30, 12)):
        with tracer.span(
            "model.generate_text",
            attributes={
                "input_tokens_estimated": input_tokens,
                "output_tokens_estimated": output_tokens,
            },
        ):
            pass
    with pytest.raises(RuntimeError), tracer.span("model.generate_text"):
        raise RuntimeError("controlled failure")
    metrics.record_resources(cpu_percent=25.0, rss_bytes=100)
    metrics.record_resources(cpu_percent=50.0, rss_bytes=80)

    snapshot = metrics.snapshot()
    operation = snapshot.operations["model.generate_text"]
    assert operation.count == 4
    assert operation.succeeded == 3
    assert operation.failed == 1
    assert operation.input_tokens_estimated == 60
    assert operation.output_tokens_estimated == 24
    assert operation.p50_ms <= operation.p95_ms <= operation.maximum_ms
    assert snapshot.resources.latest_cpu_percent == 50.0
    assert snapshot.resources.peak_cpu_percent == 50.0
    assert snapshot.resources.latest_rss_bytes == 80
    assert snapshot.resources.peak_rss_bytes == 100


def test_performance_gate_passes_boundaries_and_rejects_regressions() -> None:
    metrics = InMemoryMetricsSink()
    tracer = Tracer(metrics)
    for operation in ("api.non_model", "retrieval.hybrid", "generation.first_token"):
        with tracer.span(operation):
            pass
    snapshot = metrics.snapshot()

    passing = evaluate_performance(
        snapshot,
        total_requests=100,
        successful_requests=99,
        cross_user_leakage=0,
    )
    failing = evaluate_performance(
        snapshot,
        total_requests=100,
        successful_requests=98,
        cross_user_leakage=1,
        thresholds=PerformanceThresholds(
            non_model_api_p95_ms=0,
            retrieval_p95_ms=0,
            first_token_p95_ms=0,
        ),
    )

    assert passing.passed
    assert not failing.passed
    assert any("load_success_rate" in failure for failure in failing.failures)
    assert any("cross_user_leakage" in failure for failure in failing.failures)
    assert sum("p95" in failure for failure in failing.failures) == 3


def test_concurrent_load_keeps_every_query_trace_isolated() -> None:
    trace_sink = InMemorySpanSink()
    metrics_sink = InMemoryMetricsSink()
    tracer = Tracer(CompositeSpanSink(trace_sink, metrics_sink))
    workers = 16
    barrier = Barrier(workers)

    def query(slot: int) -> str:
        with tracer.span("agent_graph.query", attributes={"load_slot": slot}) as root:
            barrier.wait(timeout=5)
            with tracer.span("retrieval.hybrid"):
                pass
            return root.trace_id

    with ThreadPoolExecutor(max_workers=workers) as executor:
        trace_ids = tuple(executor.map(query, range(workers)))

    assert len(set(trace_ids)) == workers
    for trace_id in trace_ids:
        spans = trace_sink.spans(trace_id=trace_id)
        assert len(spans) == 2
        root = next(span for span in spans if span.name == "agent_graph.query")
        child = next(span for span in spans if span.name == "retrieval.hybrid")
        assert child.parent_span_id == root.span_id
    snapshot = metrics_sink.snapshot()
    assert snapshot.operations["agent_graph.query"].count == workers
    assert snapshot.operations["retrieval.hybrid"].count == workers
