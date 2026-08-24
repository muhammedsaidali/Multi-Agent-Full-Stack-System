"""Deterministic authorization, URL-safety, and citation controls."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit
from uuid import UUID

from packages.agent_graph.contracts import (
    AgentGraphAuthorization,
    EvidenceSource,
    ResearchEvidence,
    SynthesisDraft,
)


class AgentGraphSecurityError(ValueError):
    """A graph request or agent output violated a deterministic security boundary."""


def resolve_permitted_documents(authorization: AgentGraphAuthorization) -> tuple[UUID, ...]:
    """Return only server-authorized selections and reject any scope escalation."""

    authorized = set(authorization.authorized_document_ids)
    requested = authorization.requested_document_ids
    unauthorized = set(requested) - authorized
    if unauthorized:
        raise AgentGraphSecurityError("requested documents are outside the authorized scope")
    return requested or authorization.authorized_document_ids


def validate_research_evidence(
    evidence: tuple[ResearchEvidence, ...],
    *,
    workspace_id: UUID,
    permitted_document_ids: tuple[UUID, ...],
    web_research_enabled: bool,
) -> tuple[ResearchEvidence, ...]:
    """Reject agent-produced evidence outside deterministic local/web policy."""

    permitted = set(permitted_document_ids)
    for item in evidence:
        if item.source is EvidenceSource.WEB:
            if not web_research_enabled:
                raise AgentGraphSecurityError("web evidence is disabled for this request")
            _require_safe_external_url(item.url or "")
        elif item.workspace_id != workspace_id or item.document_id not in permitted:
            raise AgentGraphSecurityError("research evidence is outside the permitted documents")
    return evidence


def validate_synthesis_citations(
    draft: SynthesisDraft,
    evidence: tuple[ResearchEvidence, ...],
) -> tuple[bool, tuple[int, ...]]:
    """Return whether every claim cites only exact merged evidence identities."""

    allowed = {item.evidence_id for item in evidence}
    invalid = tuple(
        index
        for index, claim in enumerate(draft.claims, start=1)
        if not set(claim.evidence_ids) <= allowed
    )
    return not invalid, invalid


def _require_safe_external_url(url: str) -> None:
    parsed = urlsplit(url)
    hostname = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme.lower() != "https" or not hostname:
        raise AgentGraphSecurityError("web evidence URL must use HTTPS")
    if hostname == "localhost" or hostname.endswith((".local", ".internal", ".localhost")):
        raise AgentGraphSecurityError("web evidence URL targets a local host")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return
    if not address.is_global:
        raise AgentGraphSecurityError("web evidence URL targets a non-public address")
