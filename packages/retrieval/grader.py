"""Confidence-aware, token-budgeted evidence selection."""

from __future__ import annotations

import math
from collections.abc import Sequence
from uuid import UUID

from packages.retrieval.contracts import (
    ContextSelection,
    RerankedCandidate,
    RetrievalDecision,
)


class ContextSelectionError(ValueError):
    """Selection settings cannot produce a safe context."""


def select_context(
    candidates: Sequence[RerankedCandidate],
    *,
    token_budget: int,
    min_relevance_score: float,
) -> ContextSelection:
    """Select relevant evidence without exceeding the token budget."""

    if token_budget <= 0:
        raise ContextSelectionError("token budget must be positive")
    if not math.isfinite(min_relevance_score) or not 0 <= min_relevance_score <= 1:
        raise ContextSelectionError("minimum relevance score must be from 0 to 1")
    if not candidates:
        return ContextSelection(
            decision=RetrievalDecision.EMPTY,
            candidates=(),
            token_budget=token_budget,
            consumed_tokens=0,
        )
    ordered = sorted(
        candidates,
        key=lambda item: (
            -item.rerank_score,
            -item.fused.rrf_score,
            str(item.point_id),
        ),
    )
    relevant = [item for item in ordered if item.rerank_score >= min_relevance_score]
    low_confidence_ids = tuple(
        item.point_id for item in ordered if item.rerank_score < min_relevance_score
    )
    if not relevant:
        return ContextSelection(
            decision=RetrievalDecision.LOW_CONFIDENCE,
            candidates=(),
            token_budget=token_budget,
            consumed_tokens=0,
            low_confidence_point_ids=low_confidence_ids,
        )
    selected: list[RerankedCandidate] = []
    budget_skipped: list[UUID] = []
    consumed = 0
    for candidate in relevant:
        proposed = consumed + candidate.payload.token_count
        if proposed > token_budget:
            budget_skipped.append(candidate.point_id)
            continue
        selected.append(candidate)
        consumed = proposed
    if not selected:
        return ContextSelection(
            decision=RetrievalDecision.BUDGET_EXHAUSTED,
            candidates=(),
            token_budget=token_budget,
            consumed_tokens=0,
            low_confidence_point_ids=low_confidence_ids,
            budget_skipped_point_ids=tuple(budget_skipped),
        )
    return ContextSelection(
        decision=RetrievalDecision.ACCEPTED,
        candidates=tuple(selected),
        token_budget=token_budget,
        consumed_tokens=consumed,
        low_confidence_point_ids=low_confidence_ids,
        budget_skipped_point_ids=tuple(budget_skipped),
    )
