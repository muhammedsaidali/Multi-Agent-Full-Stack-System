"""Relational-to-Qdrant evidence projection and idempotent rebuild tests."""

from __future__ import annotations

import warnings
from collections.abc import Iterator
from sqlite3 import Connection as SQLiteConnection

import pytest
from qdrant_client import QdrantClient
from sqlalchemy import Engine, create_engine, delete, event

from packages.config import RetrievalSettings
from packages.domain import (
    Asset,
    AssetKind,
    Base,
    DocumentChildChunk,
    DocumentPage,
    DocumentParentChunk,
    DocumentVersion,
    PageExtractionMethod,
    UploadStatus,
    VisualAsset,
    VisualAssetType,
    VisualProcessingStatus,
)
from packages.retrieval import (
    DenseVectorKind,
    EvidenceIndexingService,
    EvidenceModality,
    HashedTermFrequencyEncoder,
    RetrievalScope,
)
from packages.storage import QdrantVectorStore, create_session_factory, session_scope
from packages.storage.repositories import DocumentRepository, UserRepository, WorkspaceRepository


class FixedTextEmbedder:
    model_version = "fixed-text-v1"

    def embed(self, text: str) -> list[float]:
        assert text.strip()
        return [1.0, 0.0, 0.0]


@pytest.fixture
def database_engine() -> Iterator[Engine]:
    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection: SQLiteConnection, _record: object) -> None:
        connection.create_function("char_length", 1, len)
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def test_indexer_projects_text_visual_membership_and_removes_stale_points(
    database_engine: Engine,
) -> None:
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        owner = UserRepository(session).create(email="owner@example.com", display_name="Owner")
        member = UserRepository(session).create(email="member@example.com", display_name="Member")
        workspace_repository = WorkspaceRepository(session)
        workspace = workspace_repository.create_with_owner(
            owner_user_id=owner.id,
            name="Indexing",
        )
        workspace_repository.add_member(workspace_id=workspace.id, user_id=member.id)
        document = DocumentRepository(session).create(
            workspace_id=workspace.id,
            created_by_user_id=owner.id,
            title="Retrievable",
            media_type="application/pdf",
        )
        version = DocumentVersion(
            workspace_id=workspace.id,
            document_id=document.id,
            version_number=1,
            object_key="workspace/source.pdf",
            original_filename="source.pdf",
            media_type="application/pdf",
            sha256="1" * 64,
            size_bytes=100,
            upload_status=UploadStatus.READY,
        )
        session.add(version)
        session.flush()
        page = DocumentPage(
            workspace_id=workspace.id,
            document_version_id=version.id,
            page_number=1,
            normalized_text="Account locks after five failed sign-ins.",
            extraction_method=PageExtractionMethod.TEXT,
            text_length=41,
            text_sha256="2" * 64,
            parser_version="parser-v1",
        )
        session.add(page)
        session.flush()
        parent = DocumentParentChunk(
            workspace_id=workspace.id,
            document_version_id=version.id,
            document_page_id=page.id,
            stable_id="3" * 64,
            ordinal=0,
            content="Account locks after five failed sign-ins.",
            parser_version="parser-v1",
            chunker_version="chunker-v1",
        )
        session.add(parent)
        session.flush()
        child = DocumentChildChunk(
            workspace_id=workspace.id,
            document_version_id=version.id,
            document_page_id=page.id,
            parent_chunk_id=parent.id,
            stable_id="4" * 64,
            ordinal=0,
            content="Five failed sign-ins trigger an account lock.",
            parser_version="parser-v1",
            chunker_version="chunker-v1",
        )
        original = Asset(
            workspace_id=workspace.id,
            document_version_id=version.id,
            document_page_id=page.id,
            kind=AssetKind.FIGURE,
            object_key="workspace/figure.png",
            media_type="image/png",
            sha256="5" * 64,
            size_bytes=80,
        )
        session.add_all((child, original))
        session.flush()
        visual = VisualAsset(
            workspace_id=workspace.id,
            document_version_id=version.id,
            document_page_id=page.id,
            original_asset_id=original.id,
            visual_type=VisualAssetType.CHART,
            status=VisualProcessingStatus.READY,
            sha256="5" * 64,
            media_type="image/png",
            width_pixels=640,
            height_pixels=480,
            ocr_text="Latency 180 ms",
            vision_description="Chart showing recovery latency below 200 ms.",
            image_embedding=[1.0, 0.0],
            text_embedding=[1.0, 0.0, 0.0],
            processor_version="visual-v1",
            image_embedding_model_version="image-v1",
            text_embedding_model_version="fixed-text-v1",
        )
        session.add(visual)
        session.flush()
        owner_id = owner.id
        member_id = member.id
        workspace_id = workspace.id
        document_id = document.id
        version_id = version.id
        child_id = child.id
        visual_id = visual.id

    settings = RetrievalSettings(
        qdrant_collection_name="indexing_test",
        qdrant_text_dense_vector_size=3,
        qdrant_image_dense_vector_size=2,
    )
    client = QdrantClient(":memory:")
    store = QdrantVectorStore(client, settings)
    sparse_encoder = HashedTermFrequencyEncoder(bucket_count=1024)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with session_scope(factory) as session:
            result = EvidenceIndexingService(
                session,
                store,
                dense_encoder=FixedTextEmbedder(),
                sparse_encoder=sparse_encoder,
            ).index_version(workspace_id=workspace_id, document_version_id=version_id)

    assert result.text_points == 1
    assert result.visual_points == 1
    text_scope = RetrievalScope(
        user_id=owner_id,
        workspace_id=workspace_id,
        selected_document_ids=(document_id,),
        modalities=frozenset({EvidenceModality.TEXT}),
    )
    assert [
        candidate.point_id for candidate in store.dense_search((1.0, 0.0, 0.0), scope=text_scope)
    ] == [child_id]
    member_scope = text_scope.model_copy(update={"user_id": member_id})
    assert [
        candidate.point_id
        for candidate in store.sparse_search(
            sparse_encoder.embed("failed sign-ins"),
            scope=member_scope,
        )
    ] == [child_id]
    visual_scope = text_scope.model_copy(
        update={"modalities": frozenset({EvidenceModality.VISUAL})}
    )
    assert [
        candidate.point_id
        for candidate in store.dense_search(
            (1.0, 0.0),
            scope=visual_scope,
            vector_kind=DenseVectorKind.IMAGE,
        )
    ] == [visual_id]

    with session_scope(factory) as session:
        session.execute(delete(DocumentChildChunk).where(DocumentChildChunk.id == child_id))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with session_scope(factory) as session:
            rebuilt = EvidenceIndexingService(
                session,
                store,
                dense_encoder=FixedTextEmbedder(),
                sparse_encoder=sparse_encoder,
            ).index_version(workspace_id=workspace_id, document_version_id=version_id)

    assert rebuilt.text_points == 0
    assert rebuilt.visual_points == 1
    assert store.dense_search((1.0, 0.0, 0.0), scope=text_scope) == ()
    client.close()
