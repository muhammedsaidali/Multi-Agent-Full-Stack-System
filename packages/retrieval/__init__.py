"""Tenant-filtered hybrid retrieval contracts and services."""

from packages.retrieval.contracts import (
    EvidenceModality,
    FusedCandidate,
    RetrievalChannel,
    RetrievalPayload,
    RetrievalScope,
    RetrievedCandidate,
    SparseVectorValues,
)
from packages.retrieval.fusion import deduplicate_by_parent, reciprocal_rank_fusion

__all__ = [
    "EvidenceModality",
    "FusedCandidate",
    "RetrievalChannel",
    "RetrievalPayload",
    "RetrievalScope",
    "RetrievedCandidate",
    "SparseVectorValues",
    "deduplicate_by_parent",
    "reciprocal_rank_fusion",
]
