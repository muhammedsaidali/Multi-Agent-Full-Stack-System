"""Tenant-filtered hybrid retrieval contracts and services."""

from packages.retrieval.contracts import (
    ContextSelection,
    EvidenceModality,
    FusedCandidate,
    RerankedCandidate,
    RetrievalChannel,
    RetrievalDecision,
    RetrievalPayload,
    RetrievalScope,
    RetrievedCandidate,
    SparseVectorValues,
)
from packages.retrieval.fusion import deduplicate_by_parent, reciprocal_rank_fusion
from packages.retrieval.grader import ContextSelectionError, select_context
from packages.retrieval.reranker import (
    GatewayPairwiseScorer,
    PairwiseScorer,
    RerankingError,
    rerank_candidates,
)

__all__ = [
    "ContextSelection",
    "ContextSelectionError",
    "EvidenceModality",
    "FusedCandidate",
    "GatewayPairwiseScorer",
    "PairwiseScorer",
    "RerankedCandidate",
    "RerankingError",
    "RetrievalChannel",
    "RetrievalDecision",
    "RetrievalPayload",
    "RetrievalScope",
    "RetrievedCandidate",
    "SparseVectorValues",
    "deduplicate_by_parent",
    "reciprocal_rank_fusion",
    "rerank_candidates",
    "select_context",
]
