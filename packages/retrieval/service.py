"""End-to-end hybrid retrieval orchestration before answer generation."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from packages.config import RetrievalSettings
from packages.observability import Tracer
from packages.retrieval.contracts import (
    DenseVectorKind,
    EvidenceModality,
    HybridRetrievalDiagnostics,
    HybridRetrievalResult,
    RetrievalChannel,
    RetrievalScope,
    RetrievedCandidate,
    SparseVectorValues,
)
from packages.retrieval.dense import DenseQueryEncoder
from packages.retrieval.fusion import deduplicate_by_parent, reciprocal_rank_fusion
from packages.retrieval.grader import select_context
from packages.retrieval.reranker import PairwiseScorer, rerank_candidates


class SparseQueryEncoder(Protocol):
    """Create one lexical query vector with a recorded version."""

    @property
    def model_version(self) -> str: ...

    def embed(self, text: str) -> SparseVectorValues: ...


class CandidateStore(Protocol):
    """Retrieve independently ranked Qdrant candidate pools."""

    def dense_search(
        self,
        vector: Sequence[float],
        *,
        scope: RetrievalScope,
        vector_kind: DenseVectorKind = DenseVectorKind.TEXT,
        limit: int | None = None,
    ) -> tuple[RetrievedCandidate, ...]: ...

    def sparse_search(
        self,
        vector: SparseVectorValues,
        *,
        scope: RetrievalScope,
        limit: int | None = None,
    ) -> tuple[RetrievedCandidate, ...]: ...


class HybridRetrievalError(ValueError):
    """A request cannot enter the measured retrieval pipeline."""


class HybridRetrievalService:
    """Run, diagnose, and safely select evidence without generating an answer."""

    def __init__(
        self,
        *,
        settings: RetrievalSettings,
        store: CandidateStore,
        dense_encoder: DenseQueryEncoder,
        sparse_encoder: SparseQueryEncoder,
        scorer: PairwiseScorer,
        tracer: Tracer | None = None,
    ) -> None:
        self._settings = settings
        self._store = store
        self._dense_encoder = dense_encoder
        self._sparse_encoder = sparse_encoder
        self._scorer = scorer
        self._tracer = tracer or Tracer()

    def retrieve(self, query: str, scope: RetrievalScope) -> HybridRetrievalResult:
        """Execute dense+sparse fusion, reranking, refusal, and budgeting."""

        normalized_query = query.strip()
        if not normalized_query:
            raise HybridRetrievalError("retrieval query must not be blank")
        attributes: dict[str, object] = {
            "query_characters": len(normalized_query),
            "selected_document_count": len(scope.selected_document_ids),
            "selected_version_count": len(scope.selected_version_ids),
            "modality_count": len(scope.modalities),
            "token_budget": self._settings.retrieval_context_budget,
        }
        with self._tracer.span("retrieval.hybrid", attributes=attributes):
            dense_attributes: dict[str, object] = {
                "model_version": self._dense_encoder.model_version
            }
            with self._tracer.span("retrieval.encode_dense", attributes=dense_attributes):
                dense_vector = self._dense_encoder.embed(normalized_query)
                dense_attributes["vector_dimensions"] = len(dense_vector)
            sparse_attributes: dict[str, object] = {
                "model_version": self._sparse_encoder.model_version
            }
            with self._tracer.span("retrieval.encode_sparse", attributes=sparse_attributes):
                sparse_vector = self._sparse_encoder.embed(normalized_query)
                sparse_attributes["nonzero_terms"] = len(sparse_vector.indices)
            dense_search_attributes: dict[str, object] = {}
            with self._tracer.span("retrieval.search_dense", attributes=dense_search_attributes):
                dense = self._store.dense_search(
                    dense_vector,
                    scope=scope,
                    vector_kind=DenseVectorKind.TEXT,
                    limit=self._settings.retrieval_candidate_pool_size,
                )
                dense_search_attributes["candidate_count"] = len(dense)
            sparse_search_attributes: dict[str, object] = {}
            with self._tracer.span("retrieval.search_sparse", attributes=sparse_search_attributes):
                sparse = self._store.sparse_search(
                    sparse_vector,
                    scope=scope,
                    limit=self._settings.retrieval_candidate_pool_size,
                )
                sparse_search_attributes["candidate_count"] = len(sparse)
            fusion_attributes: dict[str, object] = {}
            with self._tracer.span("retrieval.fuse", attributes=fusion_attributes):
                fused = reciprocal_rank_fusion(
                    {
                        RetrievalChannel.DENSE: dense,
                        RetrievalChannel.SPARSE: sparse,
                    },
                    rank_constant=self._settings.retrieval_rrf_rank_constant,
                )
                deduplicated = deduplicate_by_parent(fused)
                limited = deduplicated[: self._settings.retrieval_fused_candidate_limit]
                fusion_attributes.update(
                    {
                        "fused_candidate_count": len(fused),
                        "deduplicated_candidate_count": len(deduplicated),
                        "limited_candidate_count": len(limited),
                    }
                )
            rerank_attributes: dict[str, object] = {
                "model_version": self._scorer.model_version,
                "candidate_count": len(limited),
            }
            with self._tracer.span("retrieval.rerank", attributes=rerank_attributes):
                reranked = rerank_candidates(normalized_query, limited, self._scorer)
            grade_attributes: dict[str, object] = {}
            with self._tracer.span("retrieval.grade", attributes=grade_attributes):
                selection = select_context(
                    reranked,
                    token_budget=self._settings.retrieval_context_budget,
                    min_relevance_score=self._settings.retrieval_min_relevance_score,
                )
                grade_attributes.update(
                    {
                        "decision": selection.decision.value,
                        "selected_candidate_count": len(selection.candidates),
                        "consumed_tokens": selection.consumed_tokens,
                    }
                )
            attributes.update(
                {
                    "decision": selection.decision.value,
                    "dense_candidate_count": len(dense),
                    "sparse_candidate_count": len(sparse),
                    "selected_candidate_count": len(selection.candidates),
                }
            )
        unique_candidates = {candidate.point_id: candidate for candidate in (*dense, *sparse)}
        modality_counts = {
            modality: sum(
                candidate.payload.modality is modality for candidate in unique_candidates.values()
            )
            for modality in EvidenceModality
        }
        diagnostics = HybridRetrievalDiagnostics(
            dense_model_version=self._dense_encoder.model_version,
            sparse_model_version=self._sparse_encoder.model_version,
            reranker_model_version=self._scorer.model_version,
            dense_point_ids=tuple(candidate.point_id for candidate in dense),
            sparse_point_ids=tuple(candidate.point_id for candidate in sparse),
            fused_point_ids=tuple(candidate.point_id for candidate in fused),
            deduplicated_point_ids=tuple(candidate.point_id for candidate in limited),
            reranked_point_ids=tuple(candidate.point_id for candidate in reranked),
            selected_point_ids=tuple(candidate.point_id for candidate in selection.candidates),
            modality_candidate_counts=modality_counts,
            decision=selection.decision,
            consumed_tokens=selection.consumed_tokens,
        )
        return HybridRetrievalResult(
            selection=selection,
            diagnostics=diagnostics,
            reranked_candidates=reranked,
        )
