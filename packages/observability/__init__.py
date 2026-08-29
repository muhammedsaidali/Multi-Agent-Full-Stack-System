"""Observability and safe structured-logging helpers."""

from packages.observability.logging import redact_log_text, safe_exception_summary
from packages.observability.tracing import (
    TRACEPARENT_HEADER,
    FailureCategory,
    InMemorySpanSink,
    NullSpanSink,
    SpanSink,
    SpanStatus,
    TraceContext,
    Tracer,
    TraceSpan,
    classify_failure,
    current_trace_context,
    extract_trace_context,
    inject_trace_context,
    sanitize_trace_attributes,
)

__all__ = [
    "TRACEPARENT_HEADER",
    "FailureCategory",
    "InMemorySpanSink",
    "NullSpanSink",
    "SpanSink",
    "SpanStatus",
    "TraceContext",
    "TraceSpan",
    "Tracer",
    "classify_failure",
    "current_trace_context",
    "extract_trace_context",
    "inject_trace_context",
    "redact_log_text",
    "safe_exception_summary",
    "sanitize_trace_attributes",
]
