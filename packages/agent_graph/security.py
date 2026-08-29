"""Deterministic authorization, URL-safety, and citation controls."""

from __future__ import annotations

import ipaddress
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import SplitResult, urljoin, urlsplit
from uuid import UUID

from packages.agent_graph.contracts import (
    AgentGraphAuthorization,
    EvidenceSource,
    ResearchEvidence,
    SynthesisDraft,
)


class AgentGraphSecurityError(ValueError):
    """A graph request or agent output violated a deterministic security boundary."""


AddressResolver = Callable[[str, int], tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class AuthorizedExternalUrl:
    """A validated HTTPS target and the exact public addresses authorized for I/O."""

    url: str
    hostname: str
    port: int
    resolved_addresses: tuple[str, ...]


def authorize_external_url(
    url: str,
    *,
    resolve: AddressResolver,
) -> AuthorizedExternalUrl:
    """Resolve and authorize every address before an outbound adapter may connect."""

    parsed = _parse_external_url(url)
    hostname = parsed.hostname or ""
    port = parsed.port or 443
    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        addresses = resolve(hostname, port)
    else:
        addresses = (str(literal),)
    if not addresses:
        raise AgentGraphSecurityError("web evidence URL did not resolve")
    for address in addresses:
        _require_public_address(address)
    return AuthorizedExternalUrl(
        url=parsed.geturl(),
        hostname=hostname,
        port=port,
        resolved_addresses=tuple(addresses),
    )


def authorize_external_redirect(
    source_url: str,
    location: str,
    *,
    resolve: AddressResolver,
) -> AuthorizedExternalUrl:
    """Authorize a redirect independently; callers must never follow it automatically."""

    if not location.strip():
        raise AgentGraphSecurityError("external redirect location is empty")
    return authorize_external_url(urljoin(source_url, location), resolve=resolve)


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
    parsed = _parse_external_url(url)
    hostname = parsed.hostname or ""
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return
    if not address.is_global:
        raise AgentGraphSecurityError("web evidence URL targets a non-public address")


def _parse_external_url(url: str) -> SplitResult:
    parsed = urlsplit(url)
    hostname = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme.lower() != "https" or not hostname:
        raise AgentGraphSecurityError("web evidence URL must use HTTPS")
    if parsed.username is not None or parsed.password is not None:
        raise AgentGraphSecurityError("web evidence URL must not contain credentials")
    if hostname == "localhost" or hostname.endswith((".local", ".internal", ".localhost")):
        raise AgentGraphSecurityError("web evidence URL targets a local host")
    try:
        port = parsed.port
    except ValueError as error:
        raise AgentGraphSecurityError("web evidence URL has an invalid port") from error
    return parsed._replace(netloc=_normalized_netloc(hostname, port))


def _normalized_netloc(hostname: str, port: int | None) -> str:
    host = f"[{hostname}]" if ":" in hostname else hostname
    return f"{host}:{port}" if port is not None else host


def _require_public_address(value: str) -> None:
    address = ipaddress.ip_address(value.split("%", maxsplit=1)[0])
    if not address.is_global:
        raise AgentGraphSecurityError("web evidence URL targets a non-public address")
