"""Phase 09 deterministic citation, page, conflict, and scope tests."""

from __future__ import annotations

from uuid import UUID

import pytest

from packages.generation import (
    CitationScopeError,
    CitedClaim,
    GroundedAnswerDecision,
    GroundedAnswerDraft,
    InvalidCitationError,
    SourceConflict,
    validate_grounded_answer,
)
from packages.retrieval import EvidenceModality, RetrievalPayload

USER = UUID("10000000-0000-0000-0000-000000000001")
WORKSPACE = UUID("20000000-0000-0000-0000-000000000001")
DOCUMENT_A = UUID("30000000-0000-0000-0000-000000000001")
DOCUMENT_B = UUID("30000000-0000-0000-0000-000000000002")
VERSION_A = UUID("40000000-0000-0000-0000-000000000001")
PAGE_A = UUID("50000000-0000-0000-0000-000000000001")
EVIDENCE_A = UUID("70000000-0000-0000-0000-000000000001")
EVIDENCE_B = UUID("70000000-0000-0000-0000-000000000002")
UNKNOWN = UUID("70000000-0000-0000-0000-000000000099")


def _payload(
    evidence_id: UUID,
    *,
    document_id: UUID = DOCUMENT_A,
    page_number: int = 3,
    content: str = "Accounts lock after five failed sign-ins.",
    deleted: bool = False,
) -> RetrievalPayload:
    return RetrievalPayload(
        point_id=evidence_id,
        authorized_user_ids=(USER,),
        workspace_id=WORKSPACE,
        document_id=document_id,
        document_version_id=VERSION_A,
        document_page_id=PAGE_A,
        page_number=page_number,
        evidence_id=evidence_id,
        parent_id=UUID("60000000-0000-0000-0000-000000000001"),
        child_chunk_id=evidence_id,
        modality=EvidenceModality.TEXT,
        stable_id=str(evidence_id),
        content=content,
        token_count=8,
        embedding_model_version="test-embedding-v1",
        deleted=deleted,
    )


def _draft(
    evidence_ids: tuple[UUID, ...] = (EVIDENCE_A,),
    *,
    unanswered_parts: tuple[str, ...] = (),
    conflicts: tuple[SourceConflict, ...] = (),
) -> GroundedAnswerDraft:
    return GroundedAnswerDraft(
        answer="Five failed sign-ins lock the account.",
        cited_claims=(
            CitedClaim(
                claim="Five failed sign-ins lock the account.",
                evidence_ids=evidence_ids,
            ),
        ),
        unanswered_parts=unanswered_parts,
        conflicts=conflicts,
        confidence=0.97,
    )


def test_supported_fact_uses_programmatically_reconstructed_page_locator() -> None:
    result = validate_grounded_answer(_draft(), (_payload(EVIDENCE_A, page_number=3),))

    assert result.decision is GroundedAnswerDecision.ANSWERED
    assert len(result.citations) == 1
    citation = result.citations[0]
    assert citation.evidence_id == EVIDENCE_A
    assert citation.document_page_id == PAGE_A
    assert citation.page_number == 3
    assert citation.claim_numbers == (1,)
    assert citation.quoted_text == "Accounts lock after five failed sign-ins."


def test_nonexistent_model_citation_is_rejected() -> None:
    with pytest.raises(InvalidCitationError) as captured:
        validate_grounded_answer(_draft((UNKNOWN,)), (_payload(EVIDENCE_A),))

    assert captured.value.evidence_ids == (UNKNOWN,)
    assert "unapproved" in str(captured.value)


def test_conflicting_sources_remain_cited_to_both_documents() -> None:
    conflict = SourceConflict(
        summary="One source says five attempts and another says three.",
        evidence_ids=(EVIDENCE_A, EVIDENCE_B),
    )
    draft = _draft(
        (EVIDENCE_A, EVIDENCE_B),
        conflicts=(conflict,),
    )
    result = validate_grounded_answer(
        draft,
        (
            _payload(EVIDENCE_A),
            _payload(
                EVIDENCE_B,
                document_id=DOCUMENT_B,
                content="Accounts lock after three failed sign-ins.",
            ),
        ),
    )

    assert {citation.document_id for citation in result.citations} == {
        DOCUMENT_A,
        DOCUMENT_B,
    }
    assert all(citation.conflict_numbers == (1,) for citation in result.citations)


def test_unanswered_parts_make_the_verified_answer_partial() -> None:
    result = validate_grounded_answer(
        _draft(unanswered_parts=("The evidence does not state the unlock delay.",)),
        (_payload(EVIDENCE_A),),
    )

    assert result.decision is GroundedAnswerDecision.PARTIAL
    assert result.unanswered_parts == ("The evidence does not state the unlock delay.",)


def test_selected_document_and_deleted_source_boundaries_are_rechecked() -> None:
    with pytest.raises(CitationScopeError, match="selected-document"):
        validate_grounded_answer(
            _draft((EVIDENCE_B,)),
            (_payload(EVIDENCE_B, document_id=DOCUMENT_B),),
            selected_document_ids=frozenset({DOCUMENT_A}),
        )
    with pytest.raises(CitationScopeError, match="deleted evidence"):
        validate_grounded_answer(_draft(), (_payload(EVIDENCE_A, deleted=True),))
