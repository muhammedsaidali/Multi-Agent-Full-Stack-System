"""Phase 06 worker-stage document processing acceptance tests."""

from __future__ import annotations

import io
from collections.abc import Iterator
from sqlite3 import Connection as SQLiteConnection

import pytest
from PIL import Image
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import Engine, create_engine, event, func, select

from packages.domain import (
    Asset,
    Base,
    DocumentChildChunk,
    DocumentPage,
    DocumentParentChunk,
    DocumentVersion,
    IngestionJob,
    IngestionJobStatus,
    IngestionStage,
)
from packages.ingestion import (
    DocumentArtifactService,
    DocumentProcessingStageHandlers,
    IngestionJobService,
    IngestionPipeline,
    InMemoryJobQueue,
    ParentChildDocumentChunker,
    PdfDocumentParser,
    PdfiumPageRenderer,
    PdfPageImageExtractor,
    PdfPlumberTableExtractor,
)
from packages.storage import (
    InMemoryObjectStorage,
    UploadService,
    create_session_factory,
    session_scope,
)
from packages.storage.repositories import UserRepository, WorkspaceRepository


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


def make_pdf() -> bytes:
    output = io.BytesIO()
    document = SimpleDocTemplate(output, pagesize=letter)
    styles = getSampleStyleSheet()
    table = Table([["Metric", "Value"], ["Accuracy", "98%"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, "black")]))
    document.build(
        [
            Paragraph(
                "This native PDF contains enough text for deterministic document processing "
                "without invoking optical character recognition.",
                styles["BodyText"],
            ),
            Spacer(1, 12),
            table,
        ]
    )
    return output.getvalue()


def make_png() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (32, 32), "blue").save(output, format="PNG")
    return output.getvalue()


def seed_job(
    engine: Engine,
) -> tuple[InMemoryObjectStorage, object, object]:
    factory = create_session_factory(engine)
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test")
    queue = InMemoryJobQueue()
    with session_scope(factory) as session:
        user = UserRepository(session).create(email="stage@example.com", display_name="Stage")
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id,
            name="Stages",
        )
        uploaded = UploadService(session, storage, max_bytes=100_000).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="Worker source",
            original_filename="worker.pdf",
            declared_content_type="application/pdf",
            data=make_pdf(),
        )
    submitted = IngestionJobService(factory, queue, max_retries=2).submit(
        workspace_id=workspace.id,
        document_version_id=uploaded.version.id,
        requested_by_user_id=user.id,
    )
    return storage, workspace, submitted


def make_handlers(
    engine: Engine,
    storage: InMemoryObjectStorage,
) -> DocumentProcessingStageHandlers:
    renderer = PdfiumPageRenderer()
    return DocumentProcessingStageHandlers(
        create_session_factory(engine),
        storage,
        parser=PdfDocumentParser(parser_version="pdf-v1", ocr_min_text_characters=40),
        artifact_service=DocumentArtifactService(
            storage,
            page_image_extractor=PdfPageImageExtractor(
                renderer=renderer,
                extractor_version="pdfium-page-image-v1",
            ),
            table_extractor=PdfPlumberTableExtractor(extractor_version="pdfplumber-v1"),
            render_dpi=96,
        ),
        chunker=ParentChildDocumentChunker(
            chunker_version="parent-child-v1",
            parent_max_characters=200,
            child_max_characters=80,
            child_overlap_characters=10,
        ),
    )


def assert_document_graph(engine: Engine) -> None:
    factory = create_session_factory(engine)
    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(DocumentPage)) == 1
        assert session.scalar(select(func.count()).select_from(DocumentParentChunk)) >= 1
        assert session.scalar(select(func.count()).select_from(DocumentChildChunk)) >= 1
        assert session.scalar(select(func.count()).select_from(Asset)) == 2


def test_pipeline_executes_real_parse_extract_and_chunk_stages(database_engine: Engine) -> None:
    storage, _workspace, submitted = seed_job(database_engine)
    factory = create_session_factory(database_engine)
    handlers = make_handlers(database_engine, storage)

    outcome = IngestionPipeline(factory, handlers.as_mapping()).run(submitted.job_id)

    assert outcome.status is IngestionJobStatus.COMPLETED
    assert outcome.stage is IngestionStage.COMPLETED
    assert_document_graph(database_engine)


def test_new_worker_reconstructs_prerequisites_when_resuming_at_extraction(
    database_engine: Engine,
) -> None:
    storage, _workspace, submitted = seed_job(database_engine)
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        job = session.get(IngestionJob, submitted.job_id)
        assert job is not None
        job.stage = IngestionStage.EXTRACTING

    fresh_handlers = make_handlers(database_engine, storage)
    outcome = IngestionPipeline(factory, fresh_handlers.as_mapping()).run(submitted.job_id)

    assert outcome.status is IngestionJobStatus.COMPLETED
    assert_document_graph(database_engine)


def test_missing_uploaded_source_becomes_controlled_permanent_failure(
    database_engine: Engine,
) -> None:
    storage, _workspace, submitted = seed_job(database_engine)
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        job = session.get(IngestionJob, submitted.job_id)
        assert job is not None
        stored_version = session.get(DocumentVersion, job.document_version_id)
        assert stored_version is not None
        assert stored_version.object_key is not None
        source_key = stored_version.object_key
    storage.delete(source_key)

    outcome = IngestionPipeline(
        factory,
        make_handlers(database_engine, storage).as_mapping(),
    ).run(submitted.job_id)

    assert outcome.status is IngestionJobStatus.FAILED
    with session_scope(factory) as session:
        job = session.get(IngestionJob, submitted.job_id)
        assert job is not None
        assert job.failure_code == "permanent_failure"
        assert job.last_error == "uploaded document source was not found"


def test_uploaded_image_skips_pdf_only_processing_stages(database_engine: Engine) -> None:
    factory = create_session_factory(database_engine)
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test")
    queue = InMemoryJobQueue()
    with session_scope(factory) as session:
        user = UserRepository(session).create(email="image@example.com", display_name="Image")
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id,
            name="Images",
        )
        uploaded = UploadService(session, storage, max_bytes=100_000).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="Image source",
            original_filename="source.png",
            declared_content_type="image/png",
            data=make_png(),
        )
    submitted = IngestionJobService(factory, queue, max_retries=2).submit(
        workspace_id=workspace.id,
        document_version_id=uploaded.version.id,
        requested_by_user_id=user.id,
    )

    outcome = IngestionPipeline(
        factory,
        make_handlers(database_engine, storage).as_mapping(),
    ).run(submitted.job_id)

    assert outcome.status is IngestionJobStatus.COMPLETED
    assert_document_counts_are_empty(database_engine)


def assert_document_counts_are_empty(engine: Engine) -> None:
    factory = create_session_factory(engine)
    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(DocumentPage)) == 0
        assert session.scalar(select(func.count()).select_from(DocumentParentChunk)) == 0
        assert session.scalar(select(func.count()).select_from(DocumentChildChunk)) == 0
        assert session.scalar(select(func.count()).select_from(Asset)) == 0
