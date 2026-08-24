"""Deterministic citation and selected-source validation."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from uuid import UUID

from packages.generation.contracts import (
    GroundedAnswerDecision,
    GroundedAnswerDraft,
    VerifiedCitation,
    VerifiedGroundedAnswer,
)
from packages.retrieval import RetrievalPayload


class CitationValidationError(ValueError):
    """A model draft or supplied evidence cannot produce auditable citations."""


class InvalidCitationError(CitationValidationError):
    """The model cited identities absent from the approved evidence set."""

    def __init__(self, evidence_ids: Iterable[UUID]) -> None:
        self.evidence_ids = tuple(sorted(set(evidence_ids), key=str))
        super().__init__("answer contains nonexistent or unapproved evidence identifiers")


class CitationScopeError(CitationValidationError):
    """Evidence escaped the selected-document or deletion boundary."""


def validate_grounded_answer(
    draft: GroundedAnswerDraft,
    evidence: Sequence[RetrievalPayload],
    *,
    selected_document_ids: frozenset[UUID] | None = None,
) -> VerifiedGroundedAnswer:
    """Map model evidence IDs back to immutable approved source locators."""

    evidence_by_id = _validate_evidence(evidence, selected_document_ids=selected_document_ids)
    claim_usage: dict[UUID, list[int]] = defaultdict(list)
    conflict_usage: dict[UUID, list[int]] = defaultdict(list)
    cited_ids: list[UUID] = []
    for claim_number, claim in enumerate(draft.cited_claims, start=1):
        for evidence_id in claim.evidence_ids:
            cited_ids.append(evidence_id)
            claim_usage[evidence_id].append(claim_number)
    for conflict_number, conflict in enumerate(draft.conflicts, start=1):
        for evidence_id in conflict.evidence_ids:
            cited_ids.append(evidence_id)
            conflict_usage[evidence_id].append(conflict_number)
    invalid_ids = set(cited_ids) - evidence_by_id.keys()
    if invalid_ids:
        raise InvalidCitationError(invalid_ids)

    ordered_ids = tuple(dict.fromkeys(cited_ids))
    citations = tuple(
        _citation_from_payload(
            evidence_by_id[evidence_id],
            claim_numbers=tuple(claim_usage[evidence_id]),
            conflict_numbers=tuple(conflict_usage[evidence_id]),
        )
        for evidence_id in ordered_ids
    )
    decision = (
        GroundedAnswerDecision.PARTIAL
        if draft.unanswered_parts
        else GroundedAnswerDecision.ANSWERED
    )
    return VerifiedGroundedAnswer(
        decision=decision,
        answer=draft.answer,
        cited_claims=draft.cited_claims,
        citations=citations,
        unanswered_parts=draft.unanswered_parts,
        conflicts=draft.conflicts,
        confidence=draft.confidence,
    )


def _validate_evidence(
    evidence: Sequence[RetrievalPayload],
    *,
    selected_document_ids: frozenset[UUID] | None,
) -> dict[UUID, RetrievalPayload]:
    if not evidence:
        raise CitationValidationError("citation validation requires approved evidence")
    evidence_by_id = {item.evidence_id: item for item in evidence}
    if len(evidence_by_id) != len(evidence):
        raise CitationValidationError("approved evidence identifiers must be unique")
    if any(item.deleted for item in evidence):
        raise CitationScopeError("deleted evidence cannot support a new citation")
    if selected_document_ids and any(
        item.document_id not in selected_document_ids for item in evidence
    ):
        raise CitationScopeError("evidence falls outside the selected-document boundary")
    return evidence_by_id


def _citation_from_payload(
    payload: RetrievalPayload,
    *,
    claim_numbers: tuple[int, ...],
    conflict_numbers: tuple[int, ...],
) -> VerifiedCitation:
    return VerifiedCitation(
        evidence_id=payload.evidence_id,
        point_id=payload.point_id,
        document_id=payload.document_id,
        document_version_id=payload.document_version_id,
        document_page_id=payload.document_page_id,
        page_number=payload.page_number,
        child_chunk_id=payload.child_chunk_id,
        visual_asset_id=payload.visual_asset_id,
        modality=payload.modality.value,
        quoted_text=payload.content,
        claim_numbers=claim_numbers,
        conflict_numbers=conflict_numbers,
    )
