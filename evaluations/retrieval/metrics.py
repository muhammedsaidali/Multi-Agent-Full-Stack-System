"""Dependency-free information-retrieval metrics with explicit semantics."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from statistics import fmean

from evaluations.retrieval.schema import RetrievalEvaluationQuery


@dataclass(frozen=True, slots=True)
class RetrievalMetrics:
    """Macro-averaged metrics over positive labelled queries."""

    query_count: int
    precision_at_5: float
    recall_at_5: float
    hit_rate_at_5: float
    mean_reciprocal_rank: float
    mean_average_precision: float
    ndcg_at_5: float

    def to_dict(self) -> dict[str, int | float]:
        """Return a JSON-serializable metrics object."""

        return asdict(self)


def _average_precision(ranking: tuple[str, ...], relevant: set[str]) -> float:
    hits = 0
    precision_sum = 0.0
    for rank, evidence_id in enumerate(ranking, start=1):
        if evidence_id in relevant:
            hits += 1
            precision_sum += hits / rank
    return precision_sum / len(relevant)


def _ndcg_at_k(ranking: tuple[str, ...], relevance: dict[str, int], k: int) -> float:
    dcg = sum(
        (2 ** relevance.get(evidence_id, 0) - 1) / math.log2(rank + 1)
        for rank, evidence_id in enumerate(ranking[:k], start=1)
    )
    ideal_grades = sorted(relevance.values(), reverse=True)[:k]
    ideal = sum(
        (2**grade - 1) / math.log2(rank + 1) for rank, grade in enumerate(ideal_grades, start=1)
    )
    return dcg / ideal if ideal else 0.0


def compute_retrieval_metrics(
    queries: tuple[RetrievalEvaluationQuery, ...],
    rankings: dict[str, tuple[str, ...]],
    *,
    k: int = 5,
) -> RetrievalMetrics:
    """Compute macro Precision/Recall/HR/MRR/MAP/NDCG for positive queries."""

    if k <= 0:
        raise ValueError("metric cutoff must be positive")
    positive = tuple(query for query in queries if not query.should_refuse)
    if not positive:
        raise ValueError("retrieval metrics require at least one positive query")
    missing = sorted(query.query_id for query in positive if query.query_id not in rankings)
    if missing:
        raise ValueError(f"rankings are missing queries: {', '.join(missing)}")

    precisions: list[float] = []
    recalls: list[float] = []
    hits: list[float] = []
    reciprocal_ranks: list[float] = []
    average_precisions: list[float] = []
    ndcgs: list[float] = []
    for query in positive:
        ranking = rankings[query.query_id]
        relevant = set(query.relevance)
        top_k_hits = sum(item in relevant for item in ranking[:k])
        precisions.append(top_k_hits / k)
        recalls.append(top_k_hits / len(relevant))
        hits.append(float(top_k_hits > 0))
        first_relevant_rank = next(
            (rank for rank, item in enumerate(ranking, start=1) if item in relevant),
            None,
        )
        reciprocal_ranks.append(0.0 if first_relevant_rank is None else 1 / first_relevant_rank)
        average_precisions.append(_average_precision(ranking, relevant))
        ndcgs.append(_ndcg_at_k(ranking, query.relevance, k))

    return RetrievalMetrics(
        query_count=len(positive),
        precision_at_5=fmean(precisions),
        recall_at_5=fmean(recalls),
        hit_rate_at_5=fmean(hits),
        mean_reciprocal_rank=fmean(reciprocal_ranks),
        mean_average_precision=fmean(average_precisions),
        ndcg_at_5=fmean(ndcgs),
    )
