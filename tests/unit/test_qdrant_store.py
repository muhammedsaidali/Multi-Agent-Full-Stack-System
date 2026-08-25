"""Tests for the tenant-filtered Qdrant storage boundary."""

from __future__ import annotations

import warnings
from uuid import UUID

import pytest
from qdrant_client import QdrantClient, models

from packages.config import RetrievalSettings
from packages.retrieval import (
    DenseVectorKind,
    EvidenceModality,
    RetrievalChannel,
    RetrievalPayload,
    RetrievalScope,
    SparseVectorValues,
)
from packages.storage import (
    InvalidRetrievalVectorError,
    QdrantSchemaMismatchError,
    QdrantStoreError,
    QdrantVectorStore,
)

USER_A = UUID("10000000-0000-0000-0000-000000000001")
USER_B = UUID("10000000-0000-0000-0000-000000000002")
WORKSPACE_A = UUID("20000000-0000-0000-0000-000000000001")
WORKSPACE_B = UUID("20000000-0000-0000-0000-000000000002")
DOCUMENT_A = UUID("30000000-0000-0000-0000-000000000001")
DOCUMENT_B = UUID("30000000-0000-0000-0000-000000000002")
VERSION_A = UUID("40000000-0000-0000-0000-000000000001")
VERSION_B = UUID("40000000-0000-0000-0000-000000000002")
PAGE_A = UUID("50000000-0000-0000-0000-000000000001")


def _settings() -> RetrievalSettings:
    return RetrievalSettings(
        qdrant_collection_name="test_evidence",
        qdrant_text_dense_vector_size=3,
        qdrant_image_dense_vector_size=2,
    )


def _store() -> QdrantVectorStore:
    store = QdrantVectorStore(QdrantClient(":memory:"), _settings())
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        store.ensure_collection()
    return store


def _text_payload(
    ordinal: int,
    *,
    user_id: UUID = USER_A,
    workspace_id: UUID = WORKSPACE_A,
    document_id: UUID = DOCUMENT_A,
    document_version_id: UUID = VERSION_A,
    deleted: bool = False,
) -> RetrievalPayload:
    child_id = UUID(f"70000000-0000-0000-0000-{ordinal:012d}")
    parent_id = UUID(f"60000000-0000-0000-0000-{ordinal:012d}")
    return RetrievalPayload(
        point_id=child_id,
        authorized_user_ids=(user_id,),
        workspace_id=workspace_id,
        document_id=document_id,
        document_version_id=document_version_id,
        document_page_id=PAGE_A,
        page_number=1,
        evidence_id=child_id,
        parent_id=parent_id,
        child_chunk_id=child_id,
        modality=EvidenceModality.TEXT,
        stable_id=f"child-{ordinal}",
        content=f"Evidence {ordinal}",
        token_count=2,
        embedding_model_version="test-text-v1",
        deleted=deleted,
    )


def _visual_payload(ordinal: int) -> RetrievalPayload:
    visual_id = UUID(f"80000000-0000-0000-0000-{ordinal:012d}")
    return RetrievalPayload(
        point_id=visual_id,
        authorized_user_ids=(USER_A,),
        workspace_id=WORKSPACE_A,
        document_id=DOCUMENT_A,
        document_version_id=VERSION_A,
        document_page_id=PAGE_A,
        page_number=1,
        evidence_id=visual_id,
        parent_id=visual_id,
        visual_asset_id=visual_id,
        modality=EvidenceModality.VISUAL,
        stable_id=f"visual-{ordinal}",
        content=f"Visual evidence {ordinal}",
        token_count=3,
        embedding_model_version="test-image-v1",
    )


def test_ensure_collection_creates_named_dense_and_sparse_vectors() -> None:
    client = QdrantClient(":memory:")
    store = QdrantVectorStore(client, _settings())

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        store.ensure_collection()

    parameters = client.get_collection(store.collection_name).config.params
    assert isinstance(parameters.vectors, dict)
    assert parameters.vectors["text_dense"].size == 3
    assert parameters.vectors["image_dense"].size == 2
    assert parameters.sparse_vectors is not None
    assert "text_sparse" in parameters.sparse_vectors


def test_existing_collection_schema_mismatch_fails_closed() -> None:
    client = QdrantClient(":memory:")
    client.create_collection(
        collection_name="test_evidence",
        vectors_config={
            "text_dense": models.VectorParams(size=99, distance=models.Distance.COSINE),
            "image_dense": models.VectorParams(size=2, distance=models.Distance.COSINE),
        },
        sparse_vectors_config={"text_sparse": models.SparseVectorParams()},
    )

    with pytest.raises(QdrantSchemaMismatchError, match="text_dense"):
        QdrantVectorStore(client, _settings()).ensure_collection()


def test_dense_search_enforces_user_workspace_document_modality_and_deletion() -> None:
    store = _store()
    sparse = SparseVectorValues(indices=(11,), values=(1.0,))
    allowed = _text_payload(1)
    store.upsert(allowed, text_dense=(1.0, 0.0, 0.0), sparse=sparse)
    store.upsert(
        _text_payload(2, workspace_id=WORKSPACE_B, document_version_id=VERSION_B),
        text_dense=(1.0, 0.0, 0.0),
        sparse=sparse,
    )
    store.upsert(
        _text_payload(3, user_id=USER_B),
        text_dense=(1.0, 0.0, 0.0),
        sparse=sparse,
    )
    store.upsert(
        _text_payload(4, document_id=DOCUMENT_B, document_version_id=VERSION_B),
        text_dense=(1.0, 0.0, 0.0),
        sparse=sparse,
    )
    store.upsert(
        _text_payload(5, deleted=True),
        text_dense=(1.0, 0.0, 0.0),
        sparse=sparse,
    )
    store.upsert(_visual_payload(6), image_dense=(1.0, 0.0))
    scope = RetrievalScope(
        user_id=USER_A,
        workspace_id=WORKSPACE_A,
        selected_document_ids=(DOCUMENT_A,),
        modalities=frozenset({EvidenceModality.TEXT}),
    )

    results = store.dense_search((1.0, 0.0, 0.0), scope=scope)

    assert [candidate.point_id for candidate in results] == [allowed.point_id]


def test_provider_result_is_revalidated_and_cross_workspace_payload_fails_closed() -> None:
    """TC-14.2: provider-side filter failure cannot return foreign vector content."""

    foreign = _text_payload(7, workspace_id=WORKSPACE_B, document_version_id=VERSION_B)
    point = models.ScoredPoint(
        id=foreign.point_id,
        version=1,
        score=1.0,
        payload=foreign.to_qdrant_payload(),
    )
    scope = RetrievalScope(user_id=USER_A, workspace_id=WORKSPACE_A)

    with pytest.raises(QdrantStoreError, match="outside the authorized scope"):
        QdrantVectorStore._candidates(
            (point,),
            channel=RetrievalChannel.DENSE,
            scope=scope,
        )


def test_sparse_search_returns_exact_lexical_match_inside_scope() -> None:
    store = _store()
    expected = _text_payload(10)
    other = _text_payload(11)
    store.upsert(
        expected,
        text_dense=(1.0, 0.0, 0.0),
        sparse=SparseVectorValues(indices=(42,), values=(2.0,)),
    )
    store.upsert(
        other,
        text_dense=(0.0, 1.0, 0.0),
        sparse=SparseVectorValues(indices=(99,), values=(2.0,)),
    )
    scope = RetrievalScope(
        user_id=USER_A,
        workspace_id=WORKSPACE_A,
        modalities=frozenset({EvidenceModality.TEXT}),
    )

    results = store.sparse_search(
        SparseVectorValues(indices=(42,), values=(1.0,)),
        scope=scope,
    )

    assert [candidate.point_id for candidate in results] == [expected.point_id]
    assert results[0].payload.content == expected.content


def test_text_dense_vector_can_retrieve_visual_descriptions_separately() -> None:
    store = _store()
    visual = _visual_payload(15)
    store.upsert(
        visual,
        text_dense=(1.0, 0.0, 0.0),
        image_dense=(0.0, 1.0),
    )
    scope = RetrievalScope(
        user_id=USER_A,
        workspace_id=WORKSPACE_A,
        modalities=frozenset({EvidenceModality.VISUAL}),
    )

    text_results = store.dense_search(
        (1.0, 0.0, 0.0),
        scope=scope,
        vector_kind=DenseVectorKind.TEXT,
    )
    image_results = store.dense_search(
        (0.0, 1.0),
        scope=scope,
        vector_kind=DenseVectorKind.IMAGE,
    )

    assert [item.point_id for item in text_results] == [visual.point_id]
    assert [item.point_id for item in image_results] == [visual.point_id]


def test_dense_ties_are_stably_ordered_by_point_identifier() -> None:
    store = _store()
    second = _text_payload(22)
    first = _text_payload(21)
    sparse = SparseVectorValues(indices=(1,), values=(1.0,))
    store.upsert(second, text_dense=(1.0, 0.0, 0.0), sparse=sparse)
    store.upsert(first, text_dense=(1.0, 0.0, 0.0), sparse=sparse)
    scope = RetrievalScope(user_id=USER_A, workspace_id=WORKSPACE_A)

    results = store.dense_search((1.0, 0.0, 0.0), scope=scope)

    assert [candidate.point_id for candidate in results] == [first.point_id, second.point_id]
    assert [candidate.rank for candidate in results] == [1, 2]


@pytest.mark.parametrize(
    ("vector", "message"),
    [
        ((1.0, 0.0), "expected 3"),
        ((0.0, 0.0, 0.0), "must not be all zero"),
        ((float("nan"), 0.0, 1.0), "finite"),
    ],
)
def test_invalid_dense_vectors_fail_before_provider_call(
    vector: tuple[float, ...],
    message: str,
) -> None:
    store = _store()

    with pytest.raises(InvalidRetrievalVectorError, match=message):
        store.upsert(_text_payload(30), text_dense=vector)
