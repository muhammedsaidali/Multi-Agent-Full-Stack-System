"""Stable request and payload contracts for tenant-filtered evidence retrieval."""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

SearchableText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
StableIdentity = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
]


class EvidenceModality(StrEnum):
    """Separately filterable evidence representations."""

    TEXT = "text"
    VISUAL = "visual"


class DenseVectorKind(StrEnum):
    """The named dense representation queried independently of evidence modality."""

    TEXT = "text"
    IMAGE = "image"


class RetrievalChannel(StrEnum):
    """The independently diagnosable candidate source."""

    DENSE = "dense"
    SPARSE = "sparse"


class RetrievalScope(BaseModel):
    """The complete authorization and selection boundary for one retrieval."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: UUID
    workspace_id: UUID
    selected_document_ids: tuple[UUID, ...] = ()
    selected_version_ids: tuple[UUID, ...] = ()
    modalities: frozenset[EvidenceModality] = frozenset(EvidenceModality)
    include_deleted: bool = False

    @model_validator(mode="after")
    def require_unambiguous_filters(self) -> Self:
        """Reject empty modality selection and repeated identifiers."""

        if not self.modalities:
            raise ValueError("at least one evidence modality is required")
        if len(set(self.selected_document_ids)) != len(self.selected_document_ids):
            raise ValueError("selected document identifiers must be unique")
        if len(set(self.selected_version_ids)) != len(self.selected_version_ids):
            raise ValueError("selected version identifiers must be unique")
        return self


class RetrievalPayload(BaseModel):
    """Complete Qdrant payload for one text or visual evidence point."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    point_id: UUID
    authorized_user_ids: tuple[UUID, ...]
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    document_page_id: UUID | None = None
    page_number: Annotated[int | None, Field(ge=1)] = None
    evidence_id: UUID
    parent_id: UUID
    child_chunk_id: UUID | None = None
    visual_asset_id: UUID | None = None
    modality: EvidenceModality
    stable_id: StableIdentity
    content: SearchableText
    token_count: Annotated[int, Field(gt=0)]
    embedding_model_version: StableIdentity
    deleted: bool = False

    @model_validator(mode="after")
    def require_traceable_modality(self) -> Self:
        """Ensure every point has authorized users and one valid source identity."""

        if not self.authorized_user_ids:
            raise ValueError("at least one authorized user is required")
        if len(set(self.authorized_user_ids)) != len(self.authorized_user_ids):
            raise ValueError("authorized user identifiers must be unique")
        if (self.document_page_id is None) != (self.page_number is None):
            raise ValueError("document page identifier and page number must be set together")
        if self.modality is EvidenceModality.TEXT:
            if self.child_chunk_id is None or self.visual_asset_id is not None:
                raise ValueError("text evidence requires only a child chunk identifier")
            if self.evidence_id != self.child_chunk_id:
                raise ValueError("text evidence identifier must match its child chunk")
        elif self.visual_asset_id is None or self.child_chunk_id is not None:
            raise ValueError("visual evidence requires only a visual asset identifier")
        elif self.evidence_id != self.visual_asset_id:
            raise ValueError("visual evidence identifier must match its visual asset")
        return self

    def to_qdrant_payload(self) -> dict[str, object]:
        """Serialize UUIDs and enums to Qdrant's JSON-compatible payload shape."""

        return {
            "authorized_user_ids": [str(user_id) for user_id in self.authorized_user_ids],
            "workspace_id": str(self.workspace_id),
            "document_id": str(self.document_id),
            "document_version_id": str(self.document_version_id),
            "document_page_id": (
                str(self.document_page_id) if self.document_page_id is not None else None
            ),
            "page_number": self.page_number,
            "evidence_id": str(self.evidence_id),
            "parent_id": str(self.parent_id),
            "child_chunk_id": (
                str(self.child_chunk_id) if self.child_chunk_id is not None else None
            ),
            "visual_asset_id": (
                str(self.visual_asset_id) if self.visual_asset_id is not None else None
            ),
            "modality": self.modality.value,
            "stable_id": self.stable_id,
            "content": self.content,
            "token_count": self.token_count,
            "embedding_model_version": self.embedding_model_version,
            "deleted": self.deleted,
        }

    @classmethod
    def from_qdrant_payload(
        cls,
        *,
        point_id: UUID,
        payload: dict[str, object],
    ) -> RetrievalPayload:
        """Reconstruct the typed contract from a Qdrant result payload."""

        return cls.model_validate({"point_id": point_id, **payload})


class SparseVectorValues(BaseModel):
    """Validated lexical dimensions and weights for one sparse vector."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    indices: tuple[int, ...]
    values: tuple[float, ...]

    @model_validator(mode="after")
    def require_valid_sparse_values(self) -> Self:
        """Keep dimensions sorted, unique, finite, and aligned with weights."""

        if not self.indices or len(self.indices) != len(self.values):
            raise ValueError("sparse indices and values must be non-empty and equal length")
        if any(index < 0 for index in self.indices):
            raise ValueError("sparse indices must be non-negative")
        if tuple(sorted(set(self.indices))) != self.indices:
            raise ValueError("sparse indices must be sorted and unique")
        if any(not math.isfinite(value) or value == 0 for value in self.values):
            raise ValueError("sparse values must be finite and non-zero")
        return self


class RetrievedCandidate(BaseModel):
    """One typed candidate returned by an independent retrieval channel."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    point_id: UUID
    channel: RetrievalChannel
    rank: Annotated[int, Field(gt=0)]
    score: float
    payload: RetrievalPayload

    @model_validator(mode="after")
    def require_finite_score(self) -> Self:
        """Do not let provider NaN/Infinity enter ranking or diagnostics."""

        if not math.isfinite(self.score):
            raise ValueError("candidate score must be finite")
        return self


class FusedCandidate(BaseModel):
    """One candidate with inspectable per-channel ranks and RRF score."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    point_id: UUID
    payload: RetrievalPayload
    rrf_score: Annotated[float, Field(gt=0)]
    channel_ranks: dict[RetrievalChannel, Annotated[int, Field(gt=0)]]
    channel_scores: dict[RetrievalChannel, float]

    @model_validator(mode="after")
    def require_valid_diagnostics(self) -> Self:
        """Keep ranks/scores aligned and finite for later diagnostics."""

        if not self.channel_ranks or self.channel_ranks.keys() != self.channel_scores.keys():
            raise ValueError("fused channel ranks and scores must have matching keys")
        if not math.isfinite(self.rrf_score) or any(
            not math.isfinite(score) for score in self.channel_scores.values()
        ):
            raise ValueError("fused scores must be finite")
        return self


class RerankedCandidate(BaseModel):
    """A fused candidate with one validated pairwise relevance score."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fused: FusedCandidate
    rerank_score: Annotated[float, Field(ge=0, le=1)]
    reranker_model_version: StableIdentity
    rank: Annotated[int, Field(gt=0)]

    @model_validator(mode="after")
    def require_finite_rerank_score(self) -> Self:
        """Reject provider NaN/Infinity before selection."""

        if not math.isfinite(self.rerank_score):
            raise ValueError("rerank score must be finite")
        return self

    @property
    def point_id(self) -> UUID:
        """Expose the nested point identity for deterministic selection."""

        return self.fused.point_id

    @property
    def payload(self) -> RetrievalPayload:
        """Expose the nested traceable payload."""

        return self.fused.payload


class RetrievalDecision(StrEnum):
    """Why retrieval evidence was accepted or withheld."""

    ACCEPTED = "accepted"
    EMPTY = "empty"
    LOW_CONFIDENCE = "low_confidence"
    BUDGET_EXHAUSTED = "budget_exhausted"


class ContextSelection(BaseModel):
    """Token-budgeted evidence plus explicit refusal diagnostics."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision: RetrievalDecision
    candidates: tuple[RerankedCandidate, ...]
    token_budget: Annotated[int, Field(gt=0)]
    consumed_tokens: Annotated[int, Field(ge=0)]
    low_confidence_point_ids: tuple[UUID, ...] = ()
    budget_skipped_point_ids: tuple[UUID, ...] = ()

    @model_validator(mode="after")
    def require_consistent_selection(self) -> Self:
        """Ensure diagnostics agree with the selected evidence and budget."""

        if self.consumed_tokens != sum(item.payload.token_count for item in self.candidates):
            raise ValueError("consumed tokens must equal selected candidate tokens")
        if self.consumed_tokens > self.token_budget:
            raise ValueError("selected evidence exceeds the token budget")
        if self.decision is RetrievalDecision.ACCEPTED and not self.candidates:
            raise ValueError("accepted selection requires evidence")
        if self.decision is not RetrievalDecision.ACCEPTED and self.candidates:
            raise ValueError("refusal selection cannot contain evidence")
        return self


class HybridRetrievalDiagnostics(BaseModel):
    """Inspectable stage outputs and model versions for one retrieval."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dense_model_version: StableIdentity
    sparse_model_version: StableIdentity
    reranker_model_version: StableIdentity
    dense_point_ids: tuple[UUID, ...]
    sparse_point_ids: tuple[UUID, ...]
    fused_point_ids: tuple[UUID, ...]
    deduplicated_point_ids: tuple[UUID, ...]
    reranked_point_ids: tuple[UUID, ...]
    selected_point_ids: tuple[UUID, ...]
    modality_candidate_counts: dict[EvidenceModality, Annotated[int, Field(ge=0)]]
    decision: RetrievalDecision
    consumed_tokens: Annotated[int, Field(ge=0)]

    @model_validator(mode="after")
    def require_complete_modality_counts(self) -> Self:
        """Always report text and visual counts separately."""

        if set(self.modality_candidate_counts) != set(EvidenceModality):
            raise ValueError("diagnostics must contain every evidence modality count")
        if len(set(self.selected_point_ids)) != len(self.selected_point_ids):
            raise ValueError("selected diagnostic identifiers must be unique")
        return self


class HybridRetrievalResult(BaseModel):
    """Safe selected evidence plus complete stage diagnostics."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    selection: ContextSelection
    diagnostics: HybridRetrievalDiagnostics
    reranked_candidates: tuple[RerankedCandidate, ...]

    @model_validator(mode="after")
    def require_matching_selection_diagnostics(self) -> Self:
        """Prevent stored diagnostics from diverging from returned evidence."""

        selected_ids = tuple(item.point_id for item in self.selection.candidates)
        if selected_ids != self.diagnostics.selected_point_ids:
            raise ValueError("selection and diagnostics point identifiers must match")
        if self.selection.decision is not self.diagnostics.decision:
            raise ValueError("selection and diagnostics decisions must match")
        if self.selection.consumed_tokens != self.diagnostics.consumed_tokens:
            raise ValueError("selection and diagnostics token counts must match")
        reranked_ids = tuple(item.point_id for item in self.reranked_candidates)
        if reranked_ids != self.diagnostics.reranked_point_ids:
            raise ValueError("reranked candidates and diagnostics point identifiers must match")
        return self
