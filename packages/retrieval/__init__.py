"""Tenant-filtered hybrid retrieval contracts and services."""

from packages.retrieval.contracts import (
    ContextSelection,
    DenseVectorKind,
    EvidenceModality,
    FusedCandidate,
    HybridRetrievalDiagnostics,
    HybridRetrievalResult,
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
from packages.retrieval.indexing import EvidenceIndexingResult, EvidenceIndexingService
from packages.retrieval.reranker import (
    GatewayPairwiseScorer,
    PairwiseScorer,
    RerankingError,
    rerank_candidates,
)
from packages.retrieval.service import HybridRetrievalError, HybridRetrievalService
from packages.retrieval.sparse import HashedTermFrequencyEncoder, SparseEncodingError

__all__ = [
    "ContextSelection",
    "ContextSelectionError",
    "DenseVectorKind",
    "EvidenceIndexingResult",
    "EvidenceIndexingService",
    "EvidenceModality",
    "FusedCandidate",
    "GatewayPairwiseScorer",
    "HashedTermFrequencyEncoder",
    "HybridRetrievalDiagnostics",
    "HybridRetrievalError",
    "HybridRetrievalResult",
    "HybridRetrievalService",
    "PairwiseScorer",
    "RerankedCandidate",
    "RerankingError",
    "RetrievalChannel",
    "RetrievalDecision",
    "RetrievalPayload",
    "RetrievalScope",
    "RetrievedCandidate",
    "SparseEncodingError",
    "SparseVectorValues",
    "deduplicate_by_parent",
    "reciprocal_rank_fusion",
    "rerank_candidates",
    "select_context",
]
