"""Strict contracts for evidence-bound answer synthesis."""

from __future__ import annotations

import math
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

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
