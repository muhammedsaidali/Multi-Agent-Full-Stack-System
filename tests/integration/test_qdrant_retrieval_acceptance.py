"""Live Qdrant acceptance for scoped hybrid retrieval and safe refusal."""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping, Sequence
from uuid import UUID, uuid4

import pytest

from packages.config import RetrievalSettings
from packages.retrieval import (
    DenseVectorKind,
    EvidenceModality,
    FusedCandidate,
    HybridRetrievalService,
    RetrievalDecision,
    RetrievalPayload,
    RetrievalScope,
    SparseVectorValues,
)
from packages.storage import QdrantVectorStore, create_qdrant_client

pytestmark = pytest.mark.integration

USER_A = UUID("10000000-0000-0000-0000-000000000001")
USER_B = UUID("10000000-0000-0000-0000-000000000002")
WORKSPACE_A = UUID("20000000-0000-0000-0000-000000000001")
WORKSPACE_B = UUID("20000000-0000-0000-0000-000000000002")
DOCUMENT_A = UUID("30000000-0000-0000-0000-000000000001")
DOCUMENT_B = UUID("30000000-0000-0000-0000-000000000002")
VERSION_A = UUID("40000000-0000-0000-0000-000000000001")
VERSION_B = UUID("40000000-0000-0000-0000-000000000002")
PAGE_A = UUID("50000000-0000-0000-0000-000000000001")


def _payload(
    ordinal: int,
    *,
    stable_id: str,
    content: str,
    modality: EvidenceModality = EvidenceModality.TEXT,
    user_id: UUID = USER_A,
    workspace_id: UUID = WORKSPACE_A,
    document_id: UUID = DOCUMENT_A,
    version_id: UUID = VERSION_A,
    deleted: bool = False,
) -> RetrievalPayload:
    point_id = UUID(f"70000000-0000-0000-0000-{ordinal:012d}")
    identity: dict[str, object]
    if modality is EvidenceModality.TEXT:
        identity = {"child_chunk_id": point_id}
    else:
        identity = {"visual_asset_id": point_id}
    return RetrievalPayload.model_validate(
        {
            "point_id": point_id,
            "authorized_user_ids": (user_id,),
            "workspace_id": workspace_id,
            "document_id": document_id,
            "document_version_id": version_id,
            "document_page_id": PAGE_A,
            "page_number": 1,
            "evidence_id": point_id,
            "parent_id": UUID(f"60000000-0000-0000-0000-{ordinal:012d}"),
            "modality": modality,
            "stable_id": stable_id,
            "content": content,
            "token_count": 8,
            "embedding_model_version": "acceptance-embedding-v1",
            "deleted": deleted,
            **identity,
        }
    )


class FixedDenseEncoder:
    model_version = "acceptance-dense-v1"

    def embed(self, text: str) -> Sequence[float]:
        assert text
        return (1.0, 0.0, 0.0)


class FixedSparseEncoder:
    model_version = "acceptance-sparse-v1"

    def embed(self, text: str) -> SparseVectorValues:
        assert text
        return SparseVectorValues(indices=(42,), values=(1.0,))


class QueryAwareScorer:
    model_version = "acceptance-reranker-v1"

    def score(
        self,
        query: str,
        candidates: Sequence[FusedCandidate],
    ) -> Mapping[UUID, float]:
        if "lunar" in query:
            return {candidate.point_id: 0.05 for candidate in candidates}
        return {
            candidate.point_id: (
                0.95 if candidate.payload.stable_id == "account-lock-threshold" else 0.1
            )
            for candidate in candidates
        }


@pytest.fixture
def live_store() -> Iterator[tuple[QdrantVectorStore, RetrievalSettings]]:
    if os.getenv("RUN_QDRANT_TESTS") != "1":
        pytest.skip("set RUN_QDRANT_TESTS=1 to run live Qdrant acceptance")
    settings = RetrievalSettings(
        qdrant_url=os.getenv("QDRANT_URL", "http://127.0.0.1:6333"),
        qdrant_collection_name=f"phase08_acceptance_{uuid4().hex}",
        qdrant_text_dense_vector_size=3,
        qdrant_image_dense_vector_size=2,
        retrieval_min_relevance_score=0.5,
        retrieval_context_budget=32,
    )
    client = create_qdrant_client(settings)
    store = QdrantVectorStore(client, settings)
    store.ensure_collection()
    try:
        yield store, settings
    finally:
        if client.collection_exists(store.collection_name):
            client.delete_collection(store.collection_name)
        client.close()


def test_live_qdrant_enforces_all_scope_filters_and_hybrid_refusal(
    live_store: tuple[QdrantVectorStore, RetrievalSettings],
) -> None:
    store, settings = live_store
    target = _payload(
        1,
        stable_id="account-lock-threshold",
        content="ACCT-LOCK-17 locks an account after five failed sign-ins.",
    )
    same_scope_decoy = _payload(
        2,
        stable_id="password-history",
        content="Passwords cannot match the previous twelve values.",
    )
    other_workspace = _payload(
        3,
        stable_id="foreign-workspace",
        content="Foreign workspace evidence must never be returned.",
        workspace_id=WORKSPACE_B,
        version_id=VERSION_B,
    )
    other_user = _payload(
        4,
        stable_id="foreign-user",
        content="Unauthorized user evidence must never be returned.",
        user_id=USER_B,
    )
    deleted = _payload(
        5,
        stable_id="deleted-threshold",
        content="Deleted evidence must remain hidden by default.",
        deleted=True,
    )
    other_document = _payload(
        6,
        stable_id="other-document",
        content="Selected-document filters exclude this evidence.",
        document_id=DOCUMENT_B,
        version_id=VERSION_B,
    )
    visual = _payload(
        7,
        stable_id="recovery-chart",
        content="A chart shows recovery latency below 200 milliseconds.",
        modality=EvidenceModality.VISUAL,
    )
    sparse_target = SparseVectorValues(indices=(42,), values=(2.0,))
    sparse_decoy = SparseVectorValues(indices=(99,), values=(1.0,))
    store.upsert(target, text_dense=(1.0, 0.0, 0.0), sparse=sparse_target)
    store.upsert(same_scope_decoy, text_dense=(0.8, 0.2, 0.0), sparse=sparse_decoy)
    store.upsert(other_workspace, text_dense=(1.0, 0.0, 0.0), sparse=sparse_target)
    store.upsert(other_user, text_dense=(1.0, 0.0, 0.0), sparse=sparse_target)
    store.upsert(deleted, text_dense=(1.0, 0.0, 0.0), sparse=sparse_target)
    store.upsert(other_document, text_dense=(1.0, 0.0, 0.0), sparse=sparse_target)
    store.upsert(
        visual,
        text_dense=(0.9, 0.1, 0.0),
        image_dense=(1.0, 0.0),
        sparse=sparse_decoy,
    )

    text_scope = RetrievalScope(
        user_id=USER_A,
        workspace_id=WORKSPACE_A,
        selected_document_ids=(DOCUMENT_A,),
        selected_version_ids=(VERSION_A,),
        modalities=frozenset({EvidenceModality.TEXT}),
    )
    dense = store.dense_search((1.0, 0.0, 0.0), scope=text_scope)
    sparse = store.sparse_search(sparse_target, scope=text_scope)
    assert {candidate.point_id for candidate in dense} == {
        target.point_id,
        same_scope_decoy.point_id,
    }
    assert [candidate.point_id for candidate in sparse] == [target.point_id]

    visual_scope = text_scope.model_copy(
        update={"modalities": frozenset({EvidenceModality.VISUAL})}
    )
    visual_results = store.dense_search(
        (1.0, 0.0),
        scope=visual_scope,
        vector_kind=DenseVectorKind.IMAGE,
    )
    assert [candidate.point_id for candidate in visual_results] == [visual.point_id]

    deleted_scope = text_scope.model_copy(update={"include_deleted": True})
    assert deleted.point_id in {
        candidate.point_id for candidate in store.dense_search((1.0, 0.0, 0.0), scope=deleted_scope)
    }

    service = HybridRetrievalService(
        settings=settings,
        store=store,
        dense_encoder=FixedDenseEncoder(),
        sparse_encoder=FixedSparseEncoder(),
        scorer=QueryAwareScorer(),
    )
    accepted = service.retrieve("account lock threshold", text_scope)
    assert accepted.selection.decision is RetrievalDecision.ACCEPTED
    assert [candidate.point_id for candidate in accepted.selection.candidates] == [target.point_id]
    assert accepted.diagnostics.modality_candidate_counts == {
        EvidenceModality.TEXT: 2,
        EvidenceModality.VISUAL: 0,
    }

    refused = service.retrieve("lunar dragon allowance", text_scope)
    assert refused.selection.decision is RetrievalDecision.LOW_CONFIDENCE
    assert refused.selection.candidates == ()

    store.delete_document_version(workspace_id=WORKSPACE_A, document_version_id=VERSION_A)
    assert store.dense_search((1.0, 0.0, 0.0), scope=text_scope) == ()
    assert (
        store.dense_search(
            (1.0, 0.0),
            scope=visual_scope,
            vector_kind=DenseVectorKind.IMAGE,
        )
        == ()
    )
