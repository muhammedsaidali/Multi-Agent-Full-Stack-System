"""Deterministic page-aware grounded-generation metrics."""

from __future__ import annotations

from dataclasses import dataclass

from evaluations.generation.schema import (
    GenerationEvaluationQuery,
    GenerationRunDecision,
    GenerationRunEntry,
)


@dataclass(frozen=True, slots=True)
class GenerationMetrics:
    """Canonical Phase 09 quality measures over one aligned run."""

    query_count: int
    citation_correctness: float
    citation_completeness: float
    unsupported_claim_rate: float
    correct_refusal_rate: float
    decision_accuracy: float

    def to_dict(self) -> dict[str, int | float]:
        """Return a stable JSON-serializable representation."""

        return {
            "query_count": self.query_count,
            "citation_correctness": self.citation_correctness,
            "citation_completeness": self.citation_completeness,
            "unsupported_claim_rate": self.unsupported_claim_rate,
            "correct_refusal_rate": self.correct_refusal_rate,
            "decision_accuracy": self.decision_accuracy,
        }


def compute_generation_metrics(
    queries: tuple[GenerationEvaluationQuery, ...],
    entries: tuple[GenerationRunEntry, ...],
) -> GenerationMetrics:
    """Score exact citation locators, expected claims, decisions, and refusals."""

    expected = {query.query_id: query for query in queries}
    predicted = {entry.query_id: entry for entry in entries}
    cited_total = 0
    cited_correct = 0
    expected_claim_total = 0
    complete_claim_total = 0
    predicted_claim_total = 0
    unsupported_claim_total = 0
    for query_id, query in expected.items():
        entry = predicted[query_id]
        predicted_claims = {claim.claim_id: claim for claim in entry.claims}
        expected_claim_total += len(query.expected_claims)
        predicted_claim_total += len(predicted_claims)
        unsupported_claim_total += len(predicted_claims.keys() - query.expected_claims.keys())
        for claim_id, claim in predicted_claims.items():
            accepted = set(query.expected_claims.get(claim_id, ()))
            cited_total += len(claim.citations)
            cited_correct += sum(citation in accepted for citation in claim.citations)
        for claim_id, accepted_citations in query.expected_claims.items():
            predicted_claim = predicted_claims.get(claim_id)
            if predicted_claim is not None and set(predicted_claim.citations) & set(
                accepted_citations
            ):
                complete_claim_total += 1

    refusal_queries = tuple(
        query for query in queries if query.expected_decision is GenerationRunDecision.REFUSED
    )
    correct_refusals = sum(
        predicted[query.query_id].decision is GenerationRunDecision.REFUSED
        for query in refusal_queries
    )
    return GenerationMetrics(
        query_count=len(queries),
        citation_correctness=cited_correct / cited_total if cited_total else 1.0,
        citation_completeness=(
            complete_claim_total / expected_claim_total if expected_claim_total else 1.0
        ),
        unsupported_claim_rate=(
            unsupported_claim_total / predicted_claim_total if predicted_claim_total else 0.0
        ),
        correct_refusal_rate=(correct_refusals / len(refusal_queries) if refusal_queries else 1.0),
        decision_accuracy=sum(
            predicted[query.query_id].decision is query.expected_decision for query in queries
        )
        / len(queries),
    )
