"""Redacted trace contexts, spans, and deterministic failure classification."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from secrets import token_hex
from threading import Lock
from time import perf_counter
from typing import Protocol

from packages.observability.logging import REDACTED, redact_log_text

TRACEPARENT_HEADER = "traceparent"
MAX_TRACE_ATTRIBUTES = 64
MAX_TRACE_COLLECTION_ITEMS = 32
MAX_TRACE_DEPTH = 4

_TRACE_ID = re.compile(r"^[0-9a-f]{32}$")
_SPAN_ID = re.compile(r"^[0-9a-f]{16}$")
_TRACEPARENT = re.compile(
    r"^00-(?P<trace_id>[0-9a-f]{32})-(?P<span_id>[0-9a-f]{16})-(?P<flags>[0-9a-f]{2})$"
)
_SENSITIVE_KEY = re.compile(
    r"(?i)(password|passwd|secret|token|authorization|cookie|api[_-]?key|access[_-]?key)"
)
_SAFE_TOKEN_METRIC_KEY = re.compile(
    r"(?i)^(?:input_|output_)?tokens?_estimated$|^token_(?:budget|count)$|^consumed_tokens$"
)


class SpanStatus(StrEnum):
    """Terminal span outcomes with stable serialized values."""

    OK = "ok"
    ERROR = "error"
    CANCELLED = "cancelled"


class FailureCategory(StrEnum):
    """Bounded failure taxonomy shared by traces and evaluation reports."""

    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    AUTHORIZATION = "authorization"
    VALIDATION = "validation"
    CONNECTION = "connection"
    RESOURCE = "resource"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class TraceContext:
    """W3C-compatible trace and current-span identifiers."""

    trace_id: str
    span_id: str
    sampled: bool = True

    def __post_init__(self) -> None:
        if not _TRACE_ID.fullmatch(self.trace_id) or self.trace_id == "0" * 32:
            raise ValueError("trace_id must be 32 non-zero lowercase hexadecimal characters")
        if not _SPAN_ID.fullmatch(self.span_id) or self.span_id == "0" * 16:
            raise ValueError("span_id must be 16 non-zero lowercase hexadecimal characters")

    def to_traceparent(self) -> str:
        """Serialize the context without tenant data or application secrets."""

        flags = "01" if self.sampled else "00"
        return f"00-{self.trace_id}-{self.span_id}-{flags}"


@dataclass(frozen=True, slots=True)
class TraceSpan:
    """One completed, immutable, secret-safe unit of traced work."""

    trace_id: str
    span_id: str
    parent_span_id: str | None
    name: str
    started_at: datetime
    ended_at: datetime
    duration_ms: float
    status: SpanStatus
    attributes: Mapping[str, object]
    failure_category: FailureCategory | None = None
    failure_summary: str | None = None


class SpanSink(Protocol):
    """Destination boundary for completed spans."""

    def record(self, span: TraceSpan) -> None:
        """Persist or export one completed span."""


class NullSpanSink:
    """Explicit no-op sink for disabled tracing."""

    def record(self, span: TraceSpan) -> None:
        del span


class CompositeSpanSink:
    """Fan completed spans out to independently owned exporters."""

    def __init__(self, *sinks: SpanSink) -> None:
        self._sinks = sinks

    def record(self, span: TraceSpan) -> None:
        for sink in self._sinks:
            sink.record(span)


class StructuredLoggingSpanSink:
    """Emit one redacted JSON record per completed span."""

    def __init__(self, logger: logging.Logger | None = None) -> None:
        self._logger = logger or logging.getLogger("multi_agent.trace")

    def record(self, span: TraceSpan) -> None:
        payload = {
            "event": "trace_span",
            "trace_id": span.trace_id,
            "span_id": span.span_id,
            "parent_span_id": span.parent_span_id,
            "name": span.name,
            "started_at": span.started_at.isoformat(),
            "ended_at": span.ended_at.isoformat(),
            "duration_ms": span.duration_ms,
            "status": span.status.value,
            "failure_category": (
                span.failure_category.value if span.failure_category is not None else None
            ),
            "failure_summary": span.failure_summary,
            "attributes": span.attributes,
        }
        self._logger.info(json.dumps(payload, sort_keys=True, separators=(",", ":")))


class InMemorySpanSink:
    """Thread-safe test sink with trace-oriented retrieval."""

    def __init__(self) -> None:
        self._spans: list[TraceSpan] = []
        self._lock = Lock()

    def record(self, span: TraceSpan) -> None:
        with self._lock:
            self._spans.append(span)

    def spans(self, *, trace_id: str | None = None) -> tuple[TraceSpan, ...]:
        with self._lock:
            selected = (
                self._spans
                if trace_id is None
                else [span for span in self._spans if span.trace_id == trace_id]
            )
            return tuple(sorted(selected, key=lambda span: (span.started_at, span.span_id)))


_CURRENT_TRACE_CONTEXT: ContextVar[TraceContext | None] = ContextVar(
    "current_trace_context", default=None
)


def current_trace_context() -> TraceContext | None:
    """Return the task-local context without leaking it across concurrent work."""

    return _CURRENT_TRACE_CONTEXT.get()


def extract_trace_context(headers: Mapping[str, str]) -> TraceContext | None:
    """Parse a supported W3C traceparent header and reject malformed input."""

    value = next(
        (
            header_value
            for key, header_value in headers.items()
            if key.lower() == TRACEPARENT_HEADER
        ),
        None,
    )
    if value is None:
        return None
    match = _TRACEPARENT.fullmatch(value.strip().lower())
    if match is None:
        return None
    try:
        return TraceContext(
            trace_id=match.group("trace_id"),
            span_id=match.group("span_id"),
            sampled=bool(int(match.group("flags"), 16) & 1),
        )
    except ValueError:
        return None


def inject_trace_context(
    headers: Mapping[str, str], context: TraceContext | None = None
) -> dict[str, str]:
    """Copy headers and attach only the current trace identifier when available."""

    propagated = dict(headers)
    selected = context or current_trace_context()
    if selected is not None:
        propagated[TRACEPARENT_HEADER] = selected.to_traceparent()
    return propagated


def classify_failure(error: BaseException) -> FailureCategory:
    """Map implementation-specific failures into a stable bounded taxonomy."""

    if isinstance(error, asyncio.CancelledError):
        return FailureCategory.CANCELLED
    if isinstance(error, TimeoutError):
        return FailureCategory.TIMEOUT
    if isinstance(error, PermissionError):
        return FailureCategory.AUTHORIZATION
    if isinstance(error, (TypeError, ValueError)):
        return FailureCategory.VALIDATION
    if isinstance(error, ConnectionError):
        return FailureCategory.CONNECTION
    if isinstance(error, (MemoryError, OSError)):
        return FailureCategory.RESOURCE
    return FailureCategory.UNKNOWN


def sanitize_trace_attributes(attributes: Mapping[str, object]) -> dict[str, object]:
    """Bound and recursively redact structured trace attributes."""

    sanitized: dict[str, object] = {}
    for raw_key, value in list(attributes.items())[:MAX_TRACE_ATTRIBUTES]:
        key = redact_log_text(raw_key)[:128]
        sanitized[key] = (
            REDACTED if _is_sensitive_key(key) else _sanitize_trace_value(value, depth=0)
        )
    return sanitized


def _sanitize_trace_value(value: object, *, depth: int) -> object:
    if depth >= MAX_TRACE_DEPTH:
        return "[MAX_DEPTH]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return redact_log_text(value)
    if isinstance(value, Mapping):
        sanitized: dict[str, object] = {}
        for raw_key, item in list(value.items())[:MAX_TRACE_COLLECTION_ITEMS]:
            key = redact_log_text(raw_key)[:128]
            sanitized[key] = (
                REDACTED if _is_sensitive_key(key) else _sanitize_trace_value(item, depth=depth + 1)
            )
        return sanitized
    if isinstance(value, (list, tuple, set, frozenset)):
        return [
            _sanitize_trace_value(item, depth=depth + 1)
            for item in list(value)[:MAX_TRACE_COLLECTION_ITEMS]
        ]
    return redact_log_text(value)


def _is_sensitive_key(key: str) -> bool:
    return bool(_SENSITIVE_KEY.search(key) and not _SAFE_TOKEN_METRIC_KEY.fullmatch(key))


class Tracer:
    """Create nested task-local spans and export only completed records."""

    def __init__(
        self,
        sink: SpanSink | None = None,
        *,
        wall_clock: Callable[[], datetime] | None = None,
        monotonic_clock: Callable[[], float] | None = None,
    ) -> None:
        self._sink = sink or NullSpanSink()
        self._wall_clock = wall_clock or (lambda: datetime.now(UTC))
        self._monotonic_clock = monotonic_clock or perf_counter

    @contextmanager
    def span(
        self,
        name: str,
        *,
        attributes: Mapping[str, object] | None = None,
        parent: TraceContext | None = None,
    ) -> Iterator[TraceContext]:
        """Create one current span, preserving parentage across async tasks."""

        normalized_name = redact_log_text(name).strip()
        if not normalized_name:
            raise ValueError("trace span name must not be empty")

        inherited = parent or current_trace_context()
        context = TraceContext(
            trace_id=inherited.trace_id if inherited else _new_identifier(16),
            span_id=_new_identifier(8),
            sampled=inherited.sampled if inherited else True,
        )
        started_at = self._wall_clock()
        started_monotonic = self._monotonic_clock()
        token = _CURRENT_TRACE_CONTEXT.set(context)
        status = SpanStatus.OK
        failure_category: FailureCategory | None = None
        failure_summary: str | None = None
        try:
            yield context
        except BaseException as error:
            failure_category = classify_failure(error)
            status = (
                SpanStatus.CANCELLED
                if failure_category is FailureCategory.CANCELLED
                else SpanStatus.ERROR
            )
            failure_summary = redact_log_text(f"{type(error).__name__}: {error}")
            raise
        finally:
            ended_at = self._wall_clock()
            duration_ms = max(0.0, (self._monotonic_clock() - started_monotonic) * 1_000)
            _CURRENT_TRACE_CONTEXT.reset(token)
            self._sink.record(
                TraceSpan(
                    trace_id=context.trace_id,
                    span_id=context.span_id,
                    parent_span_id=inherited.span_id if inherited else None,
                    name=normalized_name,
                    started_at=started_at,
                    ended_at=ended_at,
                    duration_ms=duration_ms,
                    status=status,
                    attributes=sanitize_trace_attributes(attributes or {}),
                    failure_category=failure_category,
                    failure_summary=failure_summary,
                )
            )


def _new_identifier(byte_count: int) -> str:
    identifier = token_hex(byte_count)
    while set(identifier) == {"0"}:
        identifier = token_hex(byte_count)
    return identifier
