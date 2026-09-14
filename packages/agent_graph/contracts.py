"""Strict contracts for bounded, tenant-scoped multi-agent orchestration."""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

GraphText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class AgentKind(StrEnum):
    """Model-driven roles that may be selected by the supervisor."""

    DOCUMENT = "document_research"
    MULTIMODAL = "multimodal_research"
    WEB = "web_research"


class EvidenceSource(StrEnum):
    """Deterministically distinguish local and external evidence."""

    DOCUMENT = "document"
    VISUAL = "visual"
    WEB = "web"


class TrajectoryStatus(StrEnum):
    """Auditable outcome for one graph node or agent call."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class VerificationDecision(StrEnum):
    """Bounded action requested by the verification agent."""

    PASS = "pass"
    REVISE = "revise"
    RETRIEVE = "retrieve"


class AgentGraphOutcome(StrEnum):
    """Application-facing result of one completed graph run."""

    ANSWERED = "answered"
    PARTIAL = "partial"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class AgentGraphAuthorization(BaseModel):
    """Server-derived authorization facts that agents cannot modify."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: UUID
    workspace_id: UUID
    authorized_document_ids: tuple[UUID, ...]
    requested_document_ids: tuple[UUID, ...] = ()
    web_research_enabled: bool = False

    @model_validator(mode="after")
    def require_unique_scopes(self) -> Self:
        """Prevent ambiguous authorization and selection lists."""

        if len(set(self.authorized_document_ids)) != len(self.authorized_document_ids):
            raise ValueError("authorized document identifiers must be unique")
        if len(set(self.requested_document_ids)) != len(self.requested_document_ids):
            raise ValueError("requested document identifiers must be unique")
        return self


class AgentGraphRequest(BaseModel):
    """Complete immutable input for one tenant-owned graph execution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: UUID
    conversation_id: UUID
    source_message_id: UUID
    query: GraphText
    model_provider: Literal["ollama", "groq"] = "ollama"
    authorization: AgentGraphAuthorization


class SupervisorPlan(BaseModel):
    """Schema-constrained route and subqueries proposed by the supervisor."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agents: tuple[AgentKind, ...]
    subqueries: tuple[GraphText, ...]
    rationale: GraphText

    @model_validator(mode="after")
    def require_bounded_unique_plan(self) -> Self:
        """Reject empty, repeated, or project-limit-breaking plans."""

        if not self.agents:
            raise ValueError("a supervisor plan requires at least one research agent")
        if len(set(self.agents)) != len(self.agents):
            raise ValueError("supervisor agents must be unique")
        if not self.subqueries or len(self.subqueries) > 5:
            raise ValueError("a supervisor plan requires from one to five subqueries")
        if len(set(self.subqueries)) != len(self.subqueries):
            raise ValueError("supervisor subqueries must be unique")
        return self


class ResearchEvidence(BaseModel):
    """One traceable evidence item returned by a research agent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: UUID
    source: EvidenceSource
    content: GraphText
    relevance: Annotated[float, Field(ge=0, le=1)]
    workspace_id: UUID | None = None
    document_id: UUID | None = None
    url: GraphText | None = None

    @model_validator(mode="after")
    def require_traceable_source(self) -> Self:
        """Keep local evidence document-owned and web evidence URL-owned."""

        if not math.isfinite(self.relevance):
            raise ValueError("evidence relevance must be finite")
        if self.source is EvidenceSource.WEB:
            if self.workspace_id is not None or self.document_id is not None or self.url is None:
                raise ValueError("web evidence requires only an external URL")
            parsed = urlsplit(self.url)
            if parsed.scheme.lower() != "https" or not parsed.hostname:
                raise ValueError("web evidence requires an absolute HTTPS URL")
        elif self.workspace_id is None or self.document_id is None or self.url is not None:
            raise ValueError("local evidence requires workspace and document identifiers")
        return self


class ResearchResult(BaseModel):
    """One agent's result for one bounded retrieval attempt."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent: AgentKind
    attempt: Annotated[int, Field(ge=1, le=2)]
    query: GraphText
    evidence: tuple[ResearchEvidence, ...] = ()
    error: GraphText | None = None

    @model_validator(mode="after")
    def require_success_or_failure(self) -> Self:
        """A failed branch cannot smuggle evidence into the merge."""

        if self.error is not None and self.evidence:
            raise ValueError("failed research cannot contain evidence")
        return self


class SynthesisClaim(BaseModel):
    """One answer claim tied only to merged evidence identifiers."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: GraphText
    evidence_ids: tuple[UUID, ...]

    @model_validator(mode="after")
    def require_unique_evidence(self) -> Self:
        """Every claim needs at least one unambiguous source."""

        if not self.evidence_ids or len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("a synthesis claim requires unique evidence identifiers")
        return self


class SynthesisDraft(BaseModel):
    """Answer proposed before verification and deterministic citation checks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    answer: GraphText
    claims: tuple[SynthesisClaim, ...]
    unanswered_parts: tuple[GraphText, ...] = ()


class VerificationResult(BaseModel):
    """Structured verifier decision with bounded feedback."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision: VerificationDecision
    feedback: GraphText


class TrajectoryEvent(BaseModel):
    """One deterministically ordered node/agent execution record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ordinal: Annotated[int, Field(gt=0)]
    node: GraphText
    status: TrajectoryStatus
    detail: GraphText
    retrieval_attempt: Annotated[int, Field(ge=0, le=2)] = 0
    synthesis_revision: Annotated[int, Field(ge=0, le=1)] = 0


class AgentFailure(BaseModel):
    """Sanitized failure retained without leaking stack traces."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent: AgentKind
    message: GraphText


class AgentGraphResult(BaseModel):
    """Final verified or controlled partial result with complete diagnostics."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: UUID
    outcome: AgentGraphOutcome
    answer: GraphText
    claims: tuple[SynthesisClaim, ...] = ()
    evidence: tuple[ResearchEvidence, ...] = ()
    failures: tuple[AgentFailure, ...] = ()
    trajectory: tuple[TrajectoryEvent, ...]
    retrieval_attempts: Annotated[int, Field(ge=0, le=2)]
    synthesis_revisions: Annotated[int, Field(ge=0, le=1)]
    tool_calls: Annotated[int, Field(ge=0, le=12)]

    @model_validator(mode="after")
    def require_consistent_result(self) -> Self:
        """Prevent unsupported answers or unordered audit records."""

        if self.outcome is AgentGraphOutcome.INSUFFICIENT_EVIDENCE:
            if self.claims or self.evidence:
                raise ValueError("an insufficient-evidence result cannot contain claims")
        elif not self.claims or not self.evidence:
            raise ValueError("an answer requires claims and evidence")
        ordinals = tuple(event.ordinal for event in self.trajectory)
        if ordinals != tuple(sorted(ordinals)) or len(set(ordinals)) != len(ordinals):
            raise ValueError("trajectory events must have unique ascending ordinals")
        allowed = {item.evidence_id for item in self.evidence}
        if any(not set(claim.evidence_ids) <= allowed for claim in self.claims):
            raise ValueError("result claims must cite only returned evidence")
        return self
