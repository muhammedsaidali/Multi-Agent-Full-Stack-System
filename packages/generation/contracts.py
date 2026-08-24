"""Strict contracts for evidence-bound answer synthesis."""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from packages.retrieval import RetrievalDecision

GroundedText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CitedClaim(BaseModel):
    """One model-produced factual claim and its proposed evidence identities."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    claim: GroundedText
    evidence_ids: tuple[UUID, ...]

    @model_validator(mode="after")
    def require_unique_evidence(self) -> Self:
        """Require at least one unique citation for every factual claim."""

        if not self.evidence_ids:
            raise ValueError("a cited claim requires evidence")
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("claim evidence identifiers must be unique")
        return self


class SourceConflict(BaseModel):
    """A model-observed disagreement that remains tied to both sources."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    summary: GroundedText
    evidence_ids: tuple[UUID, ...]

    @model_validator(mode="after")
    def require_distinct_sources(self) -> Self:
        """A conflict must identify at least two distinct evidence records."""

        if len(set(self.evidence_ids)) < 2 or len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("a conflict requires at least two unique evidence identifiers")
        return self


class GroundedAnswerDraft(BaseModel):
    """Schema-constrained answer proposed by the model before deterministic validation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    answer: GroundedText
    cited_claims: tuple[CitedClaim, ...]
    unanswered_parts: tuple[GroundedText, ...] = ()
    conflicts: tuple[SourceConflict, ...] = ()
    confidence: Annotated[float, Field(ge=0, le=1)]

    @model_validator(mode="after")
    def require_grounded_claims(self) -> Self:
        """Do not accept an answer containing no independently citable claim."""

        if not self.cited_claims:
            raise ValueError("an answer draft requires at least one cited claim")
        if not math.isfinite(self.confidence):
            raise ValueError("answer confidence must be finite")
        return self


class GroundedPrompt(BaseModel):
    """Complete provider request plus the only citation identities it may emit."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    system_prompt: GroundedText
    user_prompt: GroundedText
    allowed_evidence_ids: tuple[UUID, ...]

    @model_validator(mode="after")
    def require_evidence(self) -> Self:
        """A generation prompt cannot exist without unique approved evidence."""

        if not self.allowed_evidence_ids:
            raise ValueError("a grounded prompt requires evidence")
        if len(set(self.allowed_evidence_ids)) != len(self.allowed_evidence_ids):
            raise ValueError("grounded prompt evidence identifiers must be unique")
        return self


class GroundedAnswerDecision(StrEnum):
    """Whether approved evidence supports all or only part of the question."""

    ANSWERED = "answered"
    PARTIAL = "partial"


class VerifiedCitation(BaseModel):
    """A model-independent locator reconstructed from one approved evidence payload."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: UUID
    point_id: UUID
    document_id: UUID
    document_version_id: UUID
    document_page_id: UUID | None = None
    page_number: Annotated[int | None, Field(ge=1)] = None
    child_chunk_id: UUID | None = None
    visual_asset_id: UUID | None = None
    modality: GroundedText
    quoted_text: GroundedText
    claim_numbers: tuple[Annotated[int, Field(gt=0)], ...] = ()
    conflict_numbers: tuple[Annotated[int, Field(gt=0)], ...] = ()

    @model_validator(mode="after")
    def require_traceable_usage(self) -> Self:
        """Keep page metadata paired and require a claim or conflict reference."""

        if (self.document_page_id is None) != (self.page_number is None):
            raise ValueError("citation page identifier and number must be set together")
        if not self.claim_numbers and not self.conflict_numbers:
            raise ValueError("a verified citation must support a claim or conflict")
        if len(set(self.claim_numbers)) != len(self.claim_numbers):
            raise ValueError("citation claim numbers must be unique")
        if len(set(self.conflict_numbers)) != len(self.conflict_numbers):
            raise ValueError("citation conflict numbers must be unique")
        return self


class VerifiedGroundedAnswer(BaseModel):
    """A fully validated answer whose locators came only from approved evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision: GroundedAnswerDecision
    answer: GroundedText
    cited_claims: tuple[CitedClaim, ...]
    citations: tuple[VerifiedCitation, ...]
    unanswered_parts: tuple[GroundedText, ...] = ()
    conflicts: tuple[SourceConflict, ...] = ()
    confidence: Annotated[float, Field(ge=0, le=1)]

    @model_validator(mode="after")
    def require_consistent_decision(self) -> Self:
        """Keep partial status and the list of unsupported question parts aligned."""

        if self.decision is GroundedAnswerDecision.PARTIAL and not self.unanswered_parts:
            raise ValueError("a partial answer requires unanswered parts")
        if self.decision is GroundedAnswerDecision.ANSWERED and self.unanswered_parts:
            raise ValueError("a complete answer cannot contain unanswered parts")
        if not self.citations:
            raise ValueError("a verified answer requires citations")
        if not math.isfinite(self.confidence):
            raise ValueError("verified answer confidence must be finite")
        return self


class GroundedGenerationDecision(StrEnum):
    """Final application-facing outcome of one document-only generation request."""

    ANSWERED = "answered"
    PARTIAL = "partial"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class GroundedGenerationResult(BaseModel):
    """Safe answer or explicit refusal with bounded-attempt diagnostics."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision: GroundedGenerationDecision
    answer: GroundedText
    cited_claims: tuple[CitedClaim, ...] = ()
    citations: tuple[VerifiedCitation, ...] = ()
    unanswered_parts: tuple[GroundedText, ...] = ()
    conflicts: tuple[SourceConflict, ...] = ()
    confidence: Annotated[float, Field(ge=0, le=1)] = 0
    generation_attempts: Annotated[int, Field(ge=0, le=3)] = 0
    retrieval_decision: RetrievalDecision

    @model_validator(mode="after")
    def require_consistent_outcome(self) -> Self:
        """Keep refusal, partial, and supported-answer fields mutually consistent."""

        if self.decision is GroundedGenerationDecision.INSUFFICIENT_EVIDENCE:
            if self.cited_claims or self.citations or self.conflicts:
                raise ValueError("an insufficient-evidence response cannot contain citations")
            if self.confidence != 0 or self.generation_attempts != 0:
                raise ValueError("retrieval refusal cannot report model confidence or attempts")
            if not self.unanswered_parts:
                raise ValueError("an insufficient-evidence response requires an unanswered part")
            return self
        if self.retrieval_decision is not RetrievalDecision.ACCEPTED:
            raise ValueError("a generated answer requires accepted retrieval evidence")
        if not self.cited_claims or not self.citations or self.generation_attempts < 1:
            raise ValueError("a generated answer requires cited claims, citations, and an attempt")
        if self.decision is GroundedGenerationDecision.PARTIAL and not self.unanswered_parts:
            raise ValueError("a partial result requires unanswered parts")
        if self.decision is GroundedGenerationDecision.ANSWERED and self.unanswered_parts:
            raise ValueError("a complete result cannot contain unanswered parts")
        if not math.isfinite(self.confidence):
            raise ValueError("generation confidence must be finite")
        return self
