"""Append-only, secret-safe security audit persistence."""

from __future__ import annotations

import re
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.domain import AuditEvent
from packages.observability import redact_log_text

_AUDIT_NAME = re.compile(r"^[a-z][a-z0-9_.-]{0,99}$")
_SENSITIVE_KEY = re.compile(
    r"(?i)(password|passwd|secret|token|authorization|cookie|api[_-]?key|access[_-]?key)"
)


class AuditEventRepository:
    """Record and query immutable metadata without accepting arbitrary request bodies."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def record(
        self,
        *,
        action: str,
        resource_type: str,
        outcome: str,
        workspace_id: UUID | None = None,
        actor_user_id: UUID | None = None,
        resource_id: UUID | None = None,
        request_id: str | None = None,
        details: dict[str, object] | None = None,
    ) -> AuditEvent:
        normalized_action = _require_name(action, "action")
        normalized_resource = _require_name(resource_type, "resource_type")
        if outcome not in {"success", "denied", "failure"}:
            raise ValueError("audit outcome is unsupported")
        event = AuditEvent(
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            action=normalized_action,
            resource_type=normalized_resource,
            resource_id=resource_id,
            outcome=outcome,
            request_id=_bounded_text(request_id, 100),
            details=_safe_details(details or {}),
        )
        self._session.add(event)
        self._session.flush()
        return event

    def list_for_workspace(self, workspace_id: UUID, *, limit: int = 100) -> tuple[AuditEvent, ...]:
        if limit <= 0 or limit > 500:
            raise ValueError("audit list limit must be between 1 and 500")
        return tuple(
            self._session.scalars(
                select(AuditEvent)
                .where(AuditEvent.workspace_id == workspace_id)
                .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
                .limit(limit)
            )
        )


def _require_name(value: str, field: str) -> str:
    normalized = value.strip().lower()
    if not _AUDIT_NAME.fullmatch(normalized):
        raise ValueError(f"audit {field} is invalid")
    return normalized


def _bounded_text(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    normalized = redact_log_text(value.strip())
    return normalized[:limit] or None


def _safe_details(details: dict[str, object]) -> dict[str, object]:
    if len(details) > 20:
        raise ValueError("audit details contain too many fields")
    safe: dict[str, object] = {}
    for key, value in details.items():
        normalized_key = _require_name(key, "detail key")
        if _SENSITIVE_KEY.search(normalized_key):
            safe[normalized_key] = "[REDACTED]"
        elif isinstance(value, UUID):
            safe[normalized_key] = str(value)
        elif isinstance(value, str):
            safe[normalized_key] = redact_log_text(value)[:500]
        elif value is None or isinstance(value, bool | int | float):
            safe[normalized_key] = value
        else:
            raise ValueError("audit detail values must be scalar")
    return safe
