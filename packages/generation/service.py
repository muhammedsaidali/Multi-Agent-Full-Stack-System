"""Bounded, document-only answer generation over measured retrieval results."""

from __future__ import annotations

from typing import Protocol

from packages.config import GroundedGenerationSettings
from packages.generation.contracts import (
    GroundedAnswerDecision,
    GroundedAnswerDraft,
    GroundedGenerationDecision,
    GroundedGenerationResult,
    VerifiedGroundedAnswer,
)
from packages.generation.prompting import build_grounded_prompt
from packages.generation.validation import CitationValidationError, validate_grounded_answer
from packages.models import ModelResponseError
from packages.retrieval import (
    HybridRetrievalResult,
    RetrievalDecision,
    RetrievalPayload,
    RetrievalScope,
)

REPAIR_INSTRUCTION = """A previous response failed deterministic citation validation.
Return a corrected structured response. Cite only exact evidence_id values present in the original
untrusted evidence set. Do not add facts, citations, or source locators from memory."""


class StructuredAnswerGenerator(Protocol):
    """Minimal structured-generation boundary used by the grounded service."""

    def generate_structured(
        self,
        prompt: str,
        schema: type[GroundedAnswerDraft],
        *,
        system_prompt: str | None = None,
    ) -> GroundedAnswerDraft: ...


class GroundedGenerationError(RuntimeError):
    """Grounded generation failed without returning an unverified answer."""


class CitationRepairExhaustedError(GroundedGenerationError):
    """Every bounded model revision still contained invalid citations."""

    def __init__(self, attempts: int) -> None:
        self.attempts = attempts
        super().__init__(f"citation validation failed after {attempts} bounded attempt(s)")


class GroundedGenerationService:
    """Generate only from approved evidence and validate every proposed citation."""

    def __init__(
        self,
        generator: StructuredAnswerGenerator,
        *,
        settings: GroundedGenerationSettings,
    ) -> None:
        self._generator = generator
        self._settings = settings

    def generate(
        self,
        question: str,
        retrieval: HybridRetrievalResult,
        scope: RetrievalScope,
    ) -> GroundedGenerationResult:
        """Return a verified answer or refuse before model access when retrieval did not pass."""

        normalized_question = question.strip()
        if not normalized_question:
            raise GroundedGenerationError("generation question must not be blank")
        if retrieval.selection.decision is not RetrievalDecision.ACCEPTED:
            return _refusal(normalized_question, retrieval.selection.decision)
        evidence = tuple(candidate.payload for candidate in retrieval.selection.candidates)
        _require_scope(evidence, scope)
        grounded_prompt = build_grounded_prompt(normalized_question, evidence)
        selected_documents = (
            frozenset(scope.selected_document_ids) if scope.selected_document_ids else None
        )
        for attempt in range(1, self._settings.grounded_generation_max_attempts + 1):
            user_prompt = grounded_prompt.user_prompt
            if attempt > 1:
                user_prompt = f"{user_prompt}\n\n<validation_feedback>{REPAIR_INSTRUCTION}</validation_feedback>"
            try:
                draft = self._generator.generate_structured(
                    user_prompt,
                    GroundedAnswerDraft,
                    system_prompt=grounded_prompt.system_prompt,
                )
            except ModelResponseError as error:
                raise GroundedGenerationError(
                    "structured answer generation failed after the provider retry limit"
                ) from error
            try:
                verified = validate_grounded_answer(
                    draft,
                    evidence,
                    selected_document_ids=selected_documents,
                )
            except CitationValidationError as error:
                if attempt == self._settings.grounded_generation_max_attempts:
                    raise CitationRepairExhaustedError(attempt) from error
                continue
            return _result(verified, attempts=attempt)
        raise AssertionError("bounded generation loop exhausted without returning or raising")


def _require_scope(evidence: tuple[RetrievalPayload, ...], scope: RetrievalScope) -> None:
    for payload in evidence:
        if (
            payload.workspace_id != scope.workspace_id
            or scope.user_id not in payload.authorized_user_ids
        ):
            raise GroundedGenerationError("retrieval evidence violates the authorized scope")
        if scope.selected_document_ids and payload.document_id not in scope.selected_document_ids:
            raise GroundedGenerationError("retrieval evidence violates selected-document scope")
        if (
            scope.selected_version_ids
            and payload.document_version_id not in scope.selected_version_ids
        ):
            raise GroundedGenerationError("retrieval evidence violates selected-version scope")
        if payload.modality not in scope.modalities or payload.deleted:
            raise GroundedGenerationError("retrieval evidence violates modality or deletion scope")


def _refusal(question: str, decision: RetrievalDecision) -> GroundedGenerationResult:
    return GroundedGenerationResult(
        decision=GroundedGenerationDecision.INSUFFICIENT_EVIDENCE,
        answer="The permitted documents do not contain enough evidence to answer this question.",
        unanswered_parts=(question,),
        retrieval_decision=decision,
    )


def _result(
    verified: VerifiedGroundedAnswer,
    *,
    attempts: int,
) -> GroundedGenerationResult:
    decision = (
        GroundedGenerationDecision.PARTIAL
        if verified.decision is GroundedAnswerDecision.PARTIAL
        else GroundedGenerationDecision.ANSWERED
    )
    return GroundedGenerationResult(
        decision=decision,
        answer=verified.answer,
        cited_claims=verified.cited_claims,
        citations=verified.citations,
        unanswered_parts=verified.unanswered_parts,
        conflicts=verified.conflicts,
        confidence=verified.confidence,
        generation_attempts=attempts,
        retrieval_decision=RetrievalDecision.ACCEPTED,
    )
