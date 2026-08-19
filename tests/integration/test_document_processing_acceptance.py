"""Live PostgreSQL, MinIO, PDFium, and Tesseract Phase 06 acceptance."""

from __future__ import annotations

import io
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import pytest
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import Engine, func, select

from apps.worker.runtime import get_ingestion_pipeline
from packages.config import load_object_storage_settings, load_persistence_settings
from packages.domain import (
    Asset,
    AssetKind,
    DocumentChildChunk,
    DocumentPage,
    DocumentParentChunk,
    IngestionJobStatus,
    PageExtractionMethod,
)
from packages.ingestion import IngestionJobService, InMemoryJobQueue
from packages.storage import (
    MinioObjectStorage,
    UploadService,
    create_database_engine,
    create_minio_storage,
    create_session_factory,
    session_scope,
)
from packages.storage.repositories import UserRepository, WorkspaceRepository

if (
    os.getenv("RUN_POSTGRES_TESTS") != "1"
    or os.getenv("RUN_MINIO_TESTS") != "1"
    or os.getenv("RUN_DOCUMENT_PROCESSING_TESTS") != "1"
):
    pytest.skip(
        "set live PostgreSQL, MinIO, and document-processing flags",
        allow_module_level=True,
    )

pytestmark = [pytest.mark.integration, pytest.mark.slow]
ROOT = Path(__file__).resolve().parents[2]


def run_alembic(*arguments: str) -> None:
    subprocess.run([sys.executable, "-m", "alembic", *arguments], cwd=ROOT, check=True)


@pytest.fixture(scope="module")
def postgres_engine() -> Iterator[Engine]:
    settings = load_persistence_settings(env_file=None)
    assert str(settings.database_url).rsplit("/", 1)[-1].endswith("_test")
    run_alembic("downgrade", "base")
    run_alembic("upgrade", "head")
    engine = create_database_engine(settings)
    get_ingestion_pipeline.cache_clear()
    yield engine
    get_ingestion_pipeline.cache_clear()
    engine.dispose()
    run_alembic("downgrade", "base")


@pytest.fixture(scope="module")
def minio_storage() -> MinioObjectStorage:
    storage = create_minio_storage(load_object_storage_settings(env_file=None))
    storage.ensure_bucket()
    return storage


def make_text_table_pdf() -> bytes:
    output = io.BytesIO()
    document = SimpleDocTemplate(output, pagesize=letter)
    styles = getSampleStyleSheet()
    table = Table([["Metric", "Value"], ["Recall", "97%"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, "black")]))
    document.build(
        [
            Paragraph(
                "Hosted text PDF acceptance preserves exact version and page traceability "
                "through deterministic parent and child chunks.",
                styles["BodyText"],
            ),
            Spacer(1, 12),
            table,
        ]
    )
    return output.getvalue()


def make_scanned_page() -> bytes:
    image = Image.new("RGB", (1800, 600), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=58)
    draw.text(
        (70, 180),
        "SCANNED OCR PAGE CONTAINS READABLE ACCEPTANCE TEXT",
        fill="black",
        font=font,
    )
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def make_mixed_pdf() -> bytes:
    output = io.BytesIO()
    document = canvas.Canvas(output, pagesize=letter)
    document.drawString(
        72,
        720,
        "Native first page contains sufficient text and must not be sent through OCR.",
    )
    document.showPage()
    scanned = ImageReader(io.BytesIO(make_scanned_page()))
    document.drawImage(scanned, 36, 350, width=540, height=180)
    document.save()
    return output.getvalue()


def process_pdf(
    engine: Engine,
    storage: MinioObjectStorage,
    *,
    suffix: str,
    content: bytes,
) -> tuple[UUID, UUID]:
    factory = create_session_factory(engine)
    with session_scope(factory) as session:
        user = UserRepository(session).create(
            email=f"phase06-{suffix}@example.test",
            display_name="Phase 06",
        )
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id,
            name=f"Phase 06 {suffix}",
        )
        uploaded = UploadService(session, storage, max_bytes=5_000_000).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title=f"Phase 06 {suffix}",
            original_filename=f"{suffix}.pdf",
            declared_content_type="application/pdf",
            data=content,
        )
    submitted = IngestionJobService(factory, InMemoryJobQueue(), max_retries=2).submit(
        workspace_id=workspace.id,
        document_version_id=uploaded.version.id,
        requested_by_user_id=user.id,
    )
    outcome = get_ingestion_pipeline().run(submitted.job_id)
    assert outcome.status is IngestionJobStatus.COMPLETED
    return workspace.id, uploaded.version.id


def test_live_text_table_traceability_and_assets(
    postgres_engine: Engine,
    minio_storage: MinioObjectStorage,
) -> None:
    workspace_id, version_id = process_pdf(
        postgres_engine,
        minio_storage,
        suffix="text-table",
        content=make_text_table_pdf(),
    )
    factory = create_session_factory(postgres_engine)
    with session_scope(factory) as session:
        page = session.scalar(
            select(DocumentPage).where(DocumentPage.document_version_id == version_id)
        )
        assert page is not None
        assert page.workspace_id == workspace_id
        assert page.extraction_method is PageExtractionMethod.TEXT
        parents = list(
            session.scalars(
                select(DocumentParentChunk).where(
                    DocumentParentChunk.document_version_id == version_id
                )
            )
        )
        children = list(
            session.scalars(
                select(DocumentChildChunk).where(
                    DocumentChildChunk.document_version_id == version_id
                )
            )
        )
        assert parents and children
        parent_ids = {parent.id for parent in parents}
        assert all(child.parent_chunk_id in parent_ids for child in children)
        assert all(child.document_page_id == page.id for child in children)
        kinds = set(
            session.scalars(select(Asset.kind).where(Asset.document_version_id == version_id))
        )
        assert kinds == {AssetKind.PAGE_IMAGE, AssetKind.TABLE}


def test_live_mixed_pdf_uses_ocr_only_for_scanned_page(
    postgres_engine: Engine,
    minio_storage: MinioObjectStorage,
) -> None:
    _workspace_id, version_id = process_pdf(
        postgres_engine,
        minio_storage,
        suffix="mixed",
        content=make_mixed_pdf(),
    )
    factory = create_session_factory(postgres_engine)
    with session_scope(factory) as session:
        pages = list(
            session.scalars(
                select(DocumentPage)
                .where(DocumentPage.document_version_id == version_id)
                .order_by(DocumentPage.page_number)
            )
        )
        assert [page.extraction_method for page in pages] == [
            PageExtractionMethod.TEXT,
            PageExtractionMethod.OCR,
        ]
        assert "SCANNED" in pages[1].normalized_text.upper()
        assert pages[0].page_metadata.get("ocr_applied") is None
        assert pages[1].page_metadata["ocr_applied"] is True
        assert (
            session.scalar(
                select(func.count())
                .select_from(Asset)
                .where(
                    Asset.document_version_id == version_id,
                    Asset.kind == AssetKind.PAGE_IMAGE,
                )
            )
            == 2
        )
