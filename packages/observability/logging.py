"""Centralized secret redaction for values crossing a logging boundary."""

from __future__ import annotations

import re

REDACTED = "[REDACTED]"
MAX_LOG_VALUE_CHARACTERS = 2_000

_BEARER_TOKEN = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
_SENSITIVE_ASSIGNMENT = re.compile(
    r"(?ix)"
    r"(?P<key>[A-Za-z0-9_.-]*(?:password|passwd|secret|token|api[_-]?key|access[_-]?key)"
    r"[A-Za-z0-9_.-]*)"
    r"(?P<separator>\s*[:=]\s*)"
    r"(?P<value>[^\s,;]+)"
)
_URL_CREDENTIALS = re.compile(r"(?i)(https?://)([^/@\s:]+):([^/@\s]+)@")


def redact_log_text(value: object) -> str:
    """Return bounded single-line text with common credentials irreversibly removed."""

    text = str(value).replace("\r", "\\r").replace("\n", "\\n")
    text = _BEARER_TOKEN.sub(f"Bearer {REDACTED}", text)
    text = _URL_CREDENTIALS.sub(rf"\1{REDACTED}:{REDACTED}@", text)
    text = _SENSITIVE_ASSIGNMENT.sub(
        lambda match: f"{match.group('key')}{match.group('separator')}{REDACTED}",
        text,
    )
    if len(text) > MAX_LOG_VALUE_CHARACTERS:
        return f"{text[:MAX_LOG_VALUE_CHARACTERS]}...[TRUNCATED]"
    return text


def safe_exception_summary(error: Exception) -> str:
    """Preserve exception type and a sanitized message without traceback leakage."""

    return f"{type(error).__name__}: {redact_log_text(error)}"
