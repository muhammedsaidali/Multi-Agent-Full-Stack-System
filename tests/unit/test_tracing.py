"""Phase 15 trace-context, redaction, failure, and concurrency tests."""

from __future__ import annotations

import asyncio
import json
import logging

import pytest

from packages.observability import (
    FailureCategory,
    InMemorySpanSink,
    SpanStatus,
    StructuredLoggingSpanSink,
    TraceContext,
    Tracer,
    current_trace_context,
    extract_trace_context,
    inject_trace_context,
    sanitize_trace_attributes,
)


def test_nested_spans_form_one_complete_parented_trace() -> None:
    sink = InMemorySpanSink()
    tracer = Tracer(sink)

    with tracer.span("query", attributes={"prompt_version": "v3"}) as root:
        assert current_trace_context() == root
        with tracer.span("retrieval", attributes={"candidate_count": 12}) as child:
            assert child.trace_id == root.trace_id
            assert child.span_id != root.span_id
        assert current_trace_context() == root

    assert current_trace_context() is None
    spans = sink.spans(trace_id=root.trace_id)
    assert {span.name for span in spans} == {"query", "retrieval"}
    root_span = next(span for span in spans if span.name == "query")
    child_span = next(span for span in spans if span.name == "retrieval")
    assert root_span.parent_span_id is None
    assert child_span.parent_span_id == root.span_id
    assert all(span.status is SpanStatus.OK for span in spans)
    assert all(span.duration_ms >= 0 for span in spans)


def test_failure_trace_is_classified_redacted_and_context_is_restored() -> None:
    sink = InMemorySpanSink()
    tracer = Tracer(sink)

    with (
        pytest.raises(TimeoutError, match="provider timeout"),
        tracer.span(
            "generation",
            attributes={
                "authorization": "Bearer attribute-secret",
                "request": {"api_token": "nested-secret", "attempt": 2},
            },
        ),
    ):
        raise TimeoutError("provider timeout token=exception-secret")

    assert current_trace_context() is None
    span = sink.spans()[0]
    assert span.status is SpanStatus.ERROR
    assert span.failure_category is FailureCategory.TIMEOUT
    assert "exception-secret" not in (span.failure_summary or "")
    assert span.attributes["authorization"] == "[REDACTED]"
    assert span.attributes["request"] == {"api_token": "[REDACTED]", "attempt": 2}


def test_traceparent_round_trip_and_malformed_headers_fail_closed() -> None:
    context = TraceContext(trace_id="1" * 32, span_id="2" * 16, sampled=True)

    headers = inject_trace_context({"accept": "application/json"}, context)
    assert headers["traceparent"] == f"00-{'1' * 32}-{'2' * 16}-01"
    assert extract_trace_context(headers) == context
    assert extract_trace_context({"TraceParent": f"00-{'1' * 32}-{'2' * 16}-00"}) == TraceContext(
        trace_id="1" * 32,
        span_id="2" * 16,
        sampled=False,
    )
    assert extract_trace_context({"traceparent": "not-a-trace"}) is None
    assert extract_trace_context({"traceparent": f"00-{'0' * 32}-{'2' * 16}-01"}) is None


def test_trace_attributes_are_bounded_and_preserve_safe_metric_types() -> None:
    attributes = sanitize_trace_attributes(
        {
            "latency_ms": 12.5,
            "success": True,
            "input_tokens_estimated": 42,
            "token_budget": 6000,
            "refresh_token": "never-store",
            "message": "line one\nline two password=never-store",
            **{f"field_{index}": index for index in range(100)},
        }
    )

    assert len(attributes) == 64
    assert attributes["latency_ms"] == 12.5
    assert attributes["success"] is True
    assert attributes["input_tokens_estimated"] == 42
    assert attributes["token_budget"] == 6000
    assert attributes["refresh_token"] == "[REDACTED]"
    assert "never-store" not in str(attributes["message"])
    assert "\\n" in str(attributes["message"])


@pytest.mark.anyio
async def test_concurrent_tasks_never_share_trace_context() -> None:
    sink = InMemorySpanSink()
    tracer = Tracer(sink)
    ready = asyncio.Event()
    contexts: list[TraceContext] = []

    async def traced_task(name: str) -> None:
        with tracer.span(name) as context:
            contexts.append(context)
            if len(contexts) == 2:
                ready.set()
            await ready.wait()
            assert current_trace_context() == context

    await asyncio.gather(traced_task("user-a"), traced_task("user-b"))

    assert contexts[0].trace_id != contexts[1].trace_id
    assert current_trace_context() is None
    assert len(sink.spans()) == 2


def test_structured_span_log_is_machine_readable_and_redacted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    logger = logging.getLogger("test.trace")
    tracer = Tracer(StructuredLoggingSpanSink(logger))

    with (
        caplog.at_level(logging.INFO, logger="test.trace"),
        tracer.span(
            "model.generate_text",
            attributes={"input_tokens_estimated": 5, "api_token": "do-not-log"},
        ),
    ):
        pass

    payload = json.loads(caplog.records[-1].message)
    assert payload["event"] == "trace_span"
    assert payload["status"] == "ok"
    assert payload["attributes"]["input_tokens_estimated"] == 5
    assert payload["attributes"]["api_token"] == "[REDACTED]"
    assert "do-not-log" not in caplog.records[-1].message
