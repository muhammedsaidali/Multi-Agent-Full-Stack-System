"""Phase 09 grounded generation, refusal, repair, and scope orchestration tests."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

import pytest

from packages.config import GroundedGenerationSettings
from packages.generation import (
    CitationRepairExhaustedError,
    CitedClaim,
    GroundedAnswerDraft,
    GroundedGenerationDecision,
    GroundedGenerationError,
    GroundedGenerationService,
)
from packages.models import ModelResponseError
from packages.retrieval import (
    ContextSelection,
    EvidenceModality,
    FusedCandidate,
    HybridRetrievalDiagnostics,
    HybridRetrievalResult,
    RerankedCandidate,
    RetrievalChannel,
    RetrievalDecision,
    RetrievalPayload,
    RetrievalScope,
)

USER = UUID("10000000-0000-0000-0000-000000000001")
WORKSPACE = UUID("20000000-0000-0000-0000-000000000001")
DOCUMENT = UUID("30000000-0000-0000-0000-000000000001")
VERSION = UUID("40000000-0000-0000-0000-000000000001")
PAGE = UUID("50000000-0000-0000-0000-000000000001")
EVIDENCE = UUID("70000000-0000-0000-0000-000000000001")
UNKNOWN = UUID("70000000-0000-0000-0000-000000000099")


@dataclass
class ScriptedGenerator:
    outcomes: list[GroundedAnswerDraft | Exception]
    prompts: list[str] = field(default_factory=list)
    system_prompts: list[str | None] = field(default_factory=list)

    def generate_structured(
        self,
        prompt: str,
        schema: type[GroundedAnswerDraft],
        *,
        system_prompt: str | None = None,
    ) -> GroundedAnswerDraft:
        assert schema is GroundedAnswerDraft
        self.prompts.append(prompt)
        self.system_prompts.append(system_prompt)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _payload(*, document_id: UUID = DOCUMENT, deleted: bool = False) -> RetrievalPayload:
    return RetrievalPayload(
        point_id=EVIDENCE,
        authorized_user_ids=(USER,),
        workspace_id=WORKSPACE,
        document_id=document_id,
        document_version_id=VERSION,
        document_page_id=PAGE,
        page_number=4,
        evidence_id=EVIDENCE,
        parent_id=UUID("60000000-0000-0000-0000-000000000001"),
        child_chunk_id=EVIDENCE,
        modality=EvidenceModality.TEXT,
        stable_id="account-lock-threshold",
        content="Five failed sign-ins lock the account.",
        token_count=7,
        embedding_model_version="embedding-v1",
        deleted=deleted,
    )


def _retrieval(
    decision: RetrievalDecision = RetrievalDecision.ACCEPTED,
    *,
    payload: RetrievalPayload | None = None,
) -> HybridRetrievalResult:
    if decision is not RetrievalDecision.ACCEPTED:
        selection = ContextSelection(
            decision=decision,
            candidates=(),
            token_budget=100,
            consumed_tokens=0,
        )
        reranked: tuple[RerankedCandidate, ...] = ()
    else:
        selected_payload = payload or _payload()
        fused = FusedCandidate(
            point_id=selected_payload.point_id,
            payload=selected_payload,
            rrf_score=0.03,
            channel_ranks={RetrievalChannel.DENSE: 1},
            channel_scores={RetrievalChannel.DENSE: 0.9},
        )
        candidate = RerankedCandidate(
            fused=fused,
            rerank_score=0.95,
            reranker_model_version="reranker-v1",
            rank=1,
        )
        reranked = (candidate,)
        selection = ContextSelection(
            decision=decision,
            candidates=reranked,
            token_budget=100,
            consumed_tokens=selected_payload.token_count,
        )
    point_ids = tuple(item.point_id for item in reranked)
    diagnostics = HybridRetrievalDiagnostics(
        dense_model_version="dense-v1",
        sparse_model_version="sparse-v1",
        reranker_model_version="reranker-v1",
        dense_point_ids=point_ids,
        sparse_point_ids=(),
        fused_point_ids=point_ids,
        deduplicated_point_ids=point_ids,
        reranked_point_ids=point_ids,
        selected_point_ids=point_ids,
        modality_candidate_counts={
            EvidenceModality.TEXT: len(point_ids),
            EvidenceModality.VISUAL: 0,
        },
        decision=decision,
        consumed_tokens=selection.consumed_tokens,
    )
    return HybridRetrievalResult(
        selection=selection,
        diagnostics=diagnostics,
        reranked_candidates=reranked,
    )


def _draft(evidence_id: UUID = EVIDENCE) -> GroundedAnswerDraft:
    return GroundedAnswerDraft(
        answer="Five failed sign-ins lock the account.",
        cited_claims=(
            CitedClaim(
                claim="Five failed sign-ins lock the account.",
                evidence_ids=(evidence_id,),
            ),
        ),
        confidence=0.96,
    )


def _service(generator: ScriptedGenerator, *, attempts: int = 2) -> GroundedGenerationService:
    return GroundedGenerationService(
        generator,
        settings=GroundedGenerationSettings(grounded_generation_max_attempts=attempts),
    )


def _scope(*, document_ids: Sequence[UUID] = (DOCUMENT,)) -> RetrievalScope:
    return RetrievalScope(
        user_id=USER,
        workspace_id=WORKSPACE,
        selected_document_ids=tuple(document_ids),
    )


def test_supported_fact_generates_one_verified_page_citation() -> None:
    generator = ScriptedGenerator([_draft()])

    result = _service(generator).generate("What triggers a lock?", _retrieval(), _scope())

    assert result.decision is GroundedGenerationDecision.ANSWERED
    assert result.generation_attempts == 1
    assert result.citations[0].page_number == 4
    assert result.citations[0].evidence_id == EVIDENCE
    assert "untrusted_evidence_set" in generator.prompts[0]
    assert "Do not use outside knowledge" in (generator.system_prompts[0] or "")


@pytest.mark.parametrize(
    "decision",
    (
        RetrievalDecision.EMPTY,
        RetrievalDecision.LOW_CONFIDENCE,
        RetrievalDecision.BUDGET_EXHAUSTED,
    ),
)
def test_unsupported_question_refuses_without_calling_the_model(
    decision: RetrievalDecision,
) -> None:
    generator = ScriptedGenerator([])

    result = _service(generator).generate(
        "What is the lunar dragon allowance?",
        _retrieval(decision),
        _scope(),
    )

    assert result.decision is GroundedGenerationDecision.INSUFFICIENT_EVIDENCE
    assert result.citations == ()
    assert result.generation_attempts == 0
    assert "not contain enough evidence" in result.answer
    assert generator.prompts == []


def test_invalid_citation_is_repaired_once_with_bounded_feedback() -> None:
    generator = ScriptedGenerator([_draft(UNKNOWN), _draft()])

    result = _service(generator).generate("What triggers a lock?", _retrieval(), _scope())

    assert result.decision is GroundedGenerationDecision.ANSWERED
    assert result.generation_attempts == 2
    assert "validation_feedback" not in generator.prompts[0]
    assert "validation_feedback" in generator.prompts[1]
    assert str(UNKNOWN) not in generator.prompts[1]


def test_invalid_citations_fail_safely_after_the_configured_limit() -> None:
    generator = ScriptedGenerator([_draft(UNKNOWN), _draft(UNKNOWN)])

    with pytest.raises(CitationRepairExhaustedError) as captured:
        _service(generator).generate("What triggers a lock?", _retrieval(), _scope())

    assert captured.value.attempts == 2
    assert len(generator.prompts) == 2
    assert str(UNKNOWN) not in str(captured.value)


def test_structured_output_failure_uses_provider_retry_boundary_and_fails_safely() -> None:
    generator = ScriptedGenerator([ModelResponseError("malformed raw output: secret")])

    with pytest.raises(GroundedGenerationError, match="provider retry limit") as captured:
        _service(generator).generate("What triggers a lock?", _retrieval(), _scope())

    assert len(generator.prompts) == 1
    assert "secret" not in str(captured.value)


def test_selected_document_escape_is_rejected_before_model_access() -> None:
    generator = ScriptedGenerator([_draft()])
    other_document = UUID("30000000-0000-0000-0000-000000000002")

    with pytest.raises(GroundedGenerationError, match="selected-document"):
        _service(generator).generate(
            "What triggers a lock?",
            _retrieval(payload=_payload(document_id=other_document)),
            _scope(),
        )

    assert generator.prompts == []
