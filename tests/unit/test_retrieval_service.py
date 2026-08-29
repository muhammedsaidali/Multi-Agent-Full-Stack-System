"""Tests for the complete measured hybrid retrieval orchestration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from uuid import UUID

import pytest

from packages.config import RetrievalSettings
from packages.observability import InMemorySpanSink, Tracer
from packages.retrieval import (
    DenseVectorKind,
    EvidenceModality,
    FusedCandidate,
    HybridRetrievalError,
    HybridRetrievalService,
    RetrievalChannel,
    RetrievalDecision,
    RetrievalPayload,
    RetrievalScope,
    RetrievedCandidate,
    SparseVectorValues,
)

USER_ID = UUID("10000000-0000-0000-0000-000000000001")
WORKSPACE_ID = UUID("20000000-0000-0000-0000-000000000002")
DOCUMENT_ID = UUID("30000000-0000-0000-0000-000000000003")
VERSION_ID = UUID("40000000-0000-0000-0000-000000000004")
PAGE_ID = UUID("50000000-0000-0000-0000-000000000005")


def _payload(ordinal: int, *, modality: EvidenceModality) -> RetrievalPayload:
    point_id = UUID(f"70000000-0000-0000-0000-{ordinal:012d}")
    parent_id = UUID(f"60000000-0000-0000-0000-{ordinal:012d}")
    common: dict[str, object] = {
        "point_id": point_id,
        "authorized_user_ids": (USER_ID,),
        "workspace_id": WORKSPACE_ID,
        "document_id": DOCUMENT_ID,
        "document_version_id": VERSION_ID,
        "document_page_id": PAGE_ID,
        "page_number": 1,
        "evidence_id": point_id,
        "parent_id": parent_id,
        "modality": modality,
        "stable_id": f"evidence-{ordinal}",
        "content": f"Evidence {ordinal}",
        "token_count": 3,
        "embedding_model_version": "embedding-v1",
    }
    if modality is EvidenceModality.TEXT:
        common["child_chunk_id"] = point_id
    else:
        common["visual_asset_id"] = point_id
    return RetrievalPayload.model_validate(common)


def _candidate(
    ordinal: int,
    *,
    modality: EvidenceModality,
    channel: RetrievalChannel,
    rank: int,
) -> RetrievedCandidate:
    payload = _payload(ordinal, modality=modality)
    return RetrievedCandidate(
        point_id=payload.point_id,
        channel=channel,
        rank=rank,
        score=1 / rank,
        payload=payload,
    )


class RecordingDenseEncoder:
    model_version = "dense-test-v1"

    def __init__(self) -> None:
        self.queries: list[str] = []

    def embed(self, text: str) -> Sequence[float]:
        self.queries.append(text)
        return (1.0, 0.0, 0.0)


class RecordingSparseEncoder:
    model_version = "sparse-test-v1"

    def __init__(self) -> None:
        self.queries: list[str] = []

    def embed(self, text: str) -> SparseVectorValues:
        self.queries.append(text)
        return SparseVectorValues(indices=(42,), values=(1.0,))


class RecordingStore:
    def __init__(
        self,
        dense: tuple[RetrievedCandidate, ...],
        sparse: tuple[RetrievedCandidate, ...],
    ) -> None:
        self._dense = dense
        self._sparse = sparse
        self.calls: list[tuple[str, RetrievalScope, object, int | None]] = []

    def dense_search(
        self,
        vector: Sequence[float],
        *,
        scope: RetrievalScope,
        vector_kind: DenseVectorKind = DenseVectorKind.TEXT,
        limit: int | None = None,
    ) -> tuple[RetrievedCandidate, ...]:
        self.calls.append(("dense", scope, vector_kind, limit))
        assert tuple(vector) == (1.0, 0.0, 0.0)
        return self._dense

    def sparse_search(
        self,
        vector: SparseVectorValues,
        *,
        scope: RetrievalScope,
        limit: int | None = None,
    ) -> tuple[RetrievedCandidate, ...]:
        self.calls.append(("sparse", scope, vector, limit))
        return self._sparse


class StaticScorer:
    model_version = "reranker-test-v1"

    def __init__(self, scores: Mapping[UUID, float]) -> None:
        self.scores = scores

    def score(
        self,
        query: str,
        candidates: Sequence[FusedCandidate],
    ) -> Mapping[UUID, float]:
        assert query == "account threshold"
        assert candidates
        return self.scores


def test_service_runs_complete_hybrid_flow_and_returns_diagnostics() -> None:
    dense_a = _candidate(
        1,
        modality=EvidenceModality.TEXT,
        channel=RetrievalChannel.DENSE,
        rank=1,
    )
    dense_b = _candidate(
        2,
        modality=EvidenceModality.TEXT,
        channel=RetrievalChannel.DENSE,
        rank=2,
    )
    sparse_b = dense_b.model_copy(
        update={"channel": RetrievalChannel.SPARSE, "rank": 1, "score": 0.95}
    )
    sparse_visual = _candidate(
        3,
        modality=EvidenceModality.VISUAL,
        channel=RetrievalChannel.SPARSE,
        rank=2,
    )
    store = RecordingStore((dense_a, dense_b), (sparse_b, sparse_visual))
    dense_encoder = RecordingDenseEncoder()
    sparse_encoder = RecordingSparseEncoder()
    scorer = StaticScorer(
        {
            dense_a.point_id: 0.7,
            dense_b.point_id: 0.95,
            sparse_visual.point_id: 0.8,
        }
    )
    scope = RetrievalScope(
        user_id=USER_ID,
        workspace_id=WORKSPACE_ID,
        selected_document_ids=(DOCUMENT_ID,),
    )
    sink = InMemorySpanSink()
    service = HybridRetrievalService(
        settings=RetrievalSettings(),
        store=store,
        dense_encoder=dense_encoder,
        sparse_encoder=sparse_encoder,
        scorer=scorer,
        tracer=Tracer(sink),
    )

    result = service.retrieve("  account threshold  ", scope)

    assert result.selection.decision is RetrievalDecision.ACCEPTED
    assert [item.point_id for item in result.selection.candidates] == [
        dense_b.point_id,
        sparse_visual.point_id,
        dense_a.point_id,
    ]
    assert result.diagnostics.dense_point_ids == (dense_a.point_id, dense_b.point_id)
    assert result.diagnostics.sparse_point_ids == (dense_b.point_id, sparse_visual.point_id)
    assert result.diagnostics.modality_candidate_counts == {
        EvidenceModality.TEXT: 2,
        EvidenceModality.VISUAL: 1,
    }
    assert result.diagnostics.dense_model_version == "dense-test-v1"
    assert result.diagnostics.sparse_model_version == "sparse-test-v1"
    assert result.diagnostics.reranker_model_version == "reranker-test-v1"
    assert tuple(item.point_id for item in result.reranked_candidates) == (
        dense_b.point_id,
        sparse_visual.point_id,
        dense_a.point_id,
    )
    assert dense_encoder.queries == ["account threshold"]
    assert sparse_encoder.queries == ["account threshold"]
    assert store.calls[0] == ("dense", scope, DenseVectorKind.TEXT, 20)
    assert store.calls[1][0:2] == ("sparse", scope)
    spans = sink.spans()
    assert {span.name for span in spans} == {
        "retrieval.hybrid",
        "retrieval.encode_dense",
        "retrieval.encode_sparse",
        "retrieval.search_dense",
        "retrieval.search_sparse",
        "retrieval.fuse",
        "retrieval.rerank",
        "retrieval.grade",
    }
    root = next(span for span in spans if span.name == "retrieval.hybrid")
    assert root.attributes["decision"] == "accepted"
    assert root.attributes["selected_candidate_count"] == 3
    assert all(span.trace_id == root.trace_id for span in spans)
    serialized = " ".join(str(span.attributes) for span in spans)
    assert "account threshold" not in serialized
    assert str(USER_ID) not in serialized
    assert str(WORKSPACE_ID) not in serialized
    assert str(DOCUMENT_ID) not in serialized


def test_service_returns_low_confidence_instead_of_unrelated_context() -> None:
    weak = _candidate(
        1,
        modality=EvidenceModality.TEXT,
        channel=RetrievalChannel.DENSE,
        rank=1,
    )
    store = RecordingStore((weak,), ())
    scope = RetrievalScope(user_id=USER_ID, workspace_id=WORKSPACE_ID)
    service = HybridRetrievalService(
        settings=RetrievalSettings(retrieval_min_relevance_score=0.5),
        store=store,
        dense_encoder=RecordingDenseEncoder(),
        sparse_encoder=RecordingSparseEncoder(),
        scorer=StaticScorer({weak.point_id: 0.1}),
    )

    result = service.retrieve("account threshold", scope)

    assert result.selection.decision is RetrievalDecision.LOW_CONFIDENCE
    assert result.selection.candidates == ()
    assert result.diagnostics.selected_point_ids == ()


def test_service_rejects_blank_query_before_embedding_or_search() -> None:
    dense_encoder = RecordingDenseEncoder()
    sparse_encoder = RecordingSparseEncoder()
    store = RecordingStore((), ())
    service = HybridRetrievalService(
        settings=RetrievalSettings(),
        store=store,
        dense_encoder=dense_encoder,
        sparse_encoder=sparse_encoder,
        scorer=StaticScorer({}),
    )

    with pytest.raises(HybridRetrievalError, match="blank"):
        service.retrieve("   ", RetrievalScope(user_id=USER_ID, workspace_id=WORKSPACE_ID))

    assert dense_encoder.queries == []
    assert sparse_encoder.queries == []
    assert store.calls == []
