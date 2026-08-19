"""Phase 07 durable visual enrichment and deduplication tests."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Iterator
from dataclasses import dataclass, field
from sqlite3 import Connection as SQLiteConnection
from typing import TypeVar
from uuid import UUID

import pytest
from PIL import Image, ImageDraw
from pydantic import BaseModel
from sqlalchemy import Engine, create_engine, event, func, select

from packages.config import MultimodalProcessingSettings
from packages.domain import (
    Asset,
    AssetKind,
    Base,
    DocumentPage,
    PageExtractionMethod,
    VisualAsset,
    VisualAssetType,
    VisualProcessingStatus,
)
from packages.ingestion import (
    MultimodalImageProcessor,
    PerceptualImageEmbedder,
    VisionAnalysis,
    VisualAssetService,
)
from packages.storage import (
    InMemoryObjectStorage,
    UploadService,
    create_session_factory,
    session_scope,
)
from packages.storage.repositories import UserRepository, WorkspaceRepository

StructuredResultT = TypeVar("StructuredResultT", bound=BaseModel)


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


@dataclass
class RecordingGateway:
    structured_calls: list[bytes] = field(default_factory=list)
    original_calls: list[bytes] = field(default_factory=list)

    def analyze_image_structured(
        self,
        prompt: str,
        image: bytes,
        schema: type[StructuredResultT],
        *,
        media_type: str = "image/png",
    ) -> StructuredResultT:
        del prompt, media_type
        self.structured_calls.append(image)
        return schema.model_validate(
            VisionAnalysis(
                description="A factual retained visual.",
                readability="readable",
                confidence=0.9,
                title="Evidence",
                labels=["visible"],
                major_trends=[],
                table_markdown=None,
            ).model_dump()
        )

    def analyze_image(
        self,
        prompt: str,
        image: bytes,
        *,
        media_type: str = "image/png",
    ) -> str:
        del prompt, media_type
        self.original_calls.append(image)
        return "reasoned from original"


@dataclass
class RecordingOcr:
    text: str = "SEARCHABLE OCR"
    calls: int = 0

    def extract_text(self, image_bytes: bytes, *, languages: str) -> str:
        del image_bytes, languages
        self.calls += 1
        return self.text


@dataclass
class RecordingTextEmbedder:
    calls: list[str] = field(default_factory=list)

    @property
    def model_version(self) -> str:
        return "text-embedding-v1"

    def embed(self, text: str) -> list[float]:
        self.calls.append(text)
        return [0.6, 0.8]


def _png() -> bytes:
    image = Image.new("RGB", (180, 120), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((8, 8, 172, 112), outline="black", width=4)
    draw.text((24, 50), "VISUAL EVIDENCE", fill="blue")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _processor(gateway: RecordingGateway, ocr: RecordingOcr) -> MultimodalImageProcessor:
    settings = MultimodalProcessingSettings.model_validate(
        {
            "multimodal_thumbnail_max_pixels": 64,
            "multimodal_blur_variance_threshold": 0.01,
            "multimodal_low_confidence_threshold": 0.5,
        }
    )
    return MultimodalImageProcessor(gateway, ocr, settings)


def _service(
    session: object,
    storage: InMemoryObjectStorage,
    gateway: RecordingGateway,
    ocr: RecordingOcr,
    text_embedder: RecordingTextEmbedder,
) -> VisualAssetService:
    return VisualAssetService(
        session,  # type: ignore[arg-type]
        storage,
        _processor(gateway, ocr),
        image_embedder=PerceptualImageEmbedder(),
        text_embedder=text_embedder,
        vision_model_version="moondream:test",
        ocr_model_version="tesseract:test",
    )


def _seed_uploaded_image(
    engine: Engine,
    storage: InMemoryObjectStorage,
) -> tuple[UUID, UUID, bytes]:
    image = _png()
    factory = create_session_factory(engine)
    with session_scope(factory) as session:
        user = UserRepository(session).create(email="visual@example.test", display_name="Visual")
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id,
            name="Visual workspace",
        )
        uploaded = UploadService(session, storage, max_bytes=1_000_000).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="Photograph",
            original_filename="photo.png",
            declared_content_type="image/png",
            data=image,
        )
    return workspace.id, uploaded.version.id, image


def test_uploaded_image_persists_original_thumbnail_vectors_and_model_versions(
    database_engine: Engine,
) -> None:
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test")
    workspace_id, version_id, original = _seed_uploaded_image(database_engine, storage)
    gateway = RecordingGateway()
    text_embedder = RecordingTextEmbedder()
    factory = create_session_factory(database_engine)

    with session_scope(factory) as session:
        service = _service(session, storage, gateway, RecordingOcr(), text_embedder)
        result = service.process_uploaded_image(
            workspace_id=workspace_id,
            document_version_id=version_id,
            visual_type=VisualAssetType.PHOTOGRAPH,
        )
        reasoning = service.analyze_original(
            workspace_id=workspace_id,
            visual_asset_id=result.visual_asset.id,
            prompt="Inspect the original",
            gateway=gateway,  # type: ignore[arg-type]
        )

    visual = result.visual_asset
    assert result.created and not result.enrichment_reused
    assert visual.status is VisualProcessingStatus.READY
    assert visual.width_pixels == 180 and visual.height_pixels == 120
    assert visual.image_embedding is not None and len(visual.image_embedding) == 64
    assert visual.text_embedding == [0.6, 0.8]
    assert visual.vision_model_version == "moondream:test"
    assert visual.ocr_model_version == "tesseract:test"
    assert visual.image_embedding_model_version == "perceptual-rgb-edge-v1"
    assert visual.text_embedding_model_version == "text-embedding-v1"
    assert "A factual retained visual." in text_embedder.calls[0]
    assert reasoning == "reasoned from original"
    assert gateway.original_calls == [original]

    with session_scope(factory) as session:
        assets = list(session.scalars(select(Asset).order_by(Asset.kind)))
        assert {asset.kind for asset in assets} == {AssetKind.SOURCE, AssetKind.THUMBNAIL}
        thumbnail = next(asset for asset in assets if asset.kind is AssetKind.THUMBNAIL)
        assert storage.download(thumbnail.object_key).startswith(b"\x89PNG")


def test_same_original_is_idempotent_without_reprocessing(database_engine: Engine) -> None:
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test")
    workspace_id, version_id, _original = _seed_uploaded_image(database_engine, storage)
    gateway = RecordingGateway()
    ocr = RecordingOcr()
    text_embedder = RecordingTextEmbedder()
    factory = create_session_factory(database_engine)

    with session_scope(factory) as session:
        service = _service(session, storage, gateway, ocr, text_embedder)
        first = service.process_uploaded_image(
            workspace_id=workspace_id,
            document_version_id=version_id,
            visual_type=VisualAssetType.PHOTOGRAPH,
        )
        second = service.process_uploaded_image(
            workspace_id=workspace_id,
            document_version_id=version_id,
            visual_type=VisualAssetType.PHOTOGRAPH,
        )

    assert first.visual_asset.id == second.visual_asset.id
    assert second.created is False
    assert len(gateway.structured_calls) == 1
    assert len(text_embedder.calls) == 1


def test_duplicate_pdf_page_image_reuses_enrichment_but_keeps_each_page(
    database_engine: Engine,
) -> None:
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test")
    factory = create_session_factory(database_engine)
    image = _png()
    digest = hashlib.sha256(image).hexdigest()
    with session_scope(factory) as session:
        user = UserRepository(session).create(email="pdf@example.test", display_name="PDF")
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id,
            name="PDF workspace",
        )
        uploaded = UploadService(session, storage, max_bytes=1_000_000).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="PDF",
            original_filename="source.pdf",
            declared_content_type="application/pdf",
            data=b"%PDF-1.7\nsource",
        )
        pages = []
        for page_number in (1, 2):
            page = DocumentPage(
                workspace_id=workspace.id,
                document_version_id=uploaded.version.id,
                page_number=page_number,
                raw_text="",
                normalized_text="",
                width_points=612,
                height_points=792,
                extraction_method=PageExtractionMethod.EMPTY,
                text_length=0,
                text_sha256=hashlib.sha256(b"").hexdigest(),
                parser_version="test",
                page_metadata={},
            )
            session.add(page)
            session.flush()
            key = f"pages/{page_number}/visual.png"
            storage.upload(key=key, data=image, content_type="image/png")
            asset = Asset(
                workspace_id=workspace.id,
                document_version_id=uploaded.version.id,
                document_page_id=page.id,
                kind=AssetKind.PAGE_IMAGE,
                object_key=key,
                media_type="image/png",
                sha256=digest,
                size_bytes=len(image),
            )
            session.add(asset)
            session.flush()
            pages.append((page.id, asset.id))

    gateway = RecordingGateway()
    ocr = RecordingOcr()
    text_embedder = RecordingTextEmbedder()
    with session_scope(factory) as session:
        service = _service(session, storage, gateway, ocr, text_embedder)
        first = service.process_asset(
            workspace_id=workspace.id,
            asset_id=pages[0][1],
            visual_type=VisualAssetType.PDF_IMAGE,
        )
        second = service.process_asset(
            workspace_id=workspace.id,
            asset_id=pages[1][1],
            visual_type=VisualAssetType.PDF_IMAGE,
        )

    assert second.enrichment_reused is True
    assert first.visual_asset.document_page_id == pages[0][0]
    assert second.visual_asset.document_page_id == pages[1][0]
    assert first.visual_asset.id != second.visual_asset.id
    assert len(gateway.structured_calls) == 1
    assert ocr.calls == 1
    assert len(text_embedder.calls) == 1


def test_corrupted_retained_image_records_a_controlled_failure(database_engine: Engine) -> None:
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test")
    workspace_id, version_id, _original = _seed_uploaded_image(database_engine, storage)
    factory = create_session_factory(database_engine)
    invalid = b"corrupted image"
    key = "invalid/corrupted.png"
    storage.upload(key=key, data=invalid, content_type="image/png")
    with session_scope(factory) as session:
        asset = Asset(
            workspace_id=workspace_id,
            document_version_id=version_id,
            document_page_id=None,
            kind=AssetKind.FIGURE,
            object_key=key,
            media_type="image/png",
            sha256=hashlib.sha256(invalid).hexdigest(),
            size_bytes=len(invalid),
        )
        session.add(asset)
        session.flush()
        service = _service(
            session,
            storage,
            RecordingGateway(),
            RecordingOcr(),
            RecordingTextEmbedder(),
        )
        result = service.process_asset(
            workspace_id=workspace_id,
            asset_id=asset.id,
            visual_type=VisualAssetType.DIAGRAM,
        )

    assert result.visual_asset.status is VisualProcessingStatus.FAILED
    assert result.visual_asset.width_pixels is None
    assert result.visual_asset.height_pixels is None
    assert "corrupted or unsupported" in (result.visual_asset.failure_reason or "")
    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(VisualAsset)) == 1
