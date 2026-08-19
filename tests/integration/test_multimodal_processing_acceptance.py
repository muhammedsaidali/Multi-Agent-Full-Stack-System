"""Live PostgreSQL and MinIO Phase 07 multimodal acceptance."""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import TypeVar
from uuid import UUID

import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pydantic import BaseModel
from sqlalchemy import Engine

from packages.config import (
    MultimodalProcessingSettings,
    load_object_storage_settings,
    load_persistence_settings,
)
from packages.domain import (
    Asset,
    AssetKind,
    DocumentPage,
    PageExtractionMethod,
    VisualAsset,
    VisualAssetType,
    VisualProcessingStatus,
)
from packages.ingestion import (
    GatewayTextEmbedder,
    MultimodalImageProcessor,
    PerceptualImageEmbedder,
    TesseractOcrEngine,
    VisualAssetService,
)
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
    or os.getenv("RUN_MULTIMODAL_TESTS") != "1"
):
    pytest.skip(
        "set live PostgreSQL, MinIO, and multimodal flags",
        allow_module_level=True,
    )

pytestmark = [pytest.mark.integration, pytest.mark.slow]
ROOT = Path(__file__).resolve().parents[2]
StructuredResultT = TypeVar("StructuredResultT", bound=BaseModel)


class AcceptanceGateway:
    """Deterministic model boundary around real Phase 07 processing."""

    def __init__(self) -> None:
        self.structured_images: list[bytes] = []
        self.original_images: list[bytes] = []
        self.embedding_texts: list[str] = []

    def analyze_image_structured(
        self,
        prompt: str,
        image: bytes,
        schema: type[StructuredResultT],
        *,
        media_type: str = "image/png",
    ) -> StructuredResultT:
        del media_type
        self.structured_images.append(image)
        values: dict[str, object] = {
            "description": "A factual description of visible evidence.",
            "readability": "readable",
            "confidence": 0.92,
            "title": None,
            "labels": [],
            "major_trends": [],
            "table_markdown": None,
        }
        if "major trends" in prompt:
            values.update(
                title="Quarterly Revenue",
                labels=["Q1", "Q2", "Revenue"],
                major_trends=["Revenue increases from Q1 to Q2"],
            )
        if "table_markdown" in prompt:
            values["table_markdown"] = "| Item | Value |\n| --- | --- |\n| Alpha | 12 |"
        return schema.model_validate(values)

    def generate_embedding(self, text: str) -> list[float]:
        self.embedding_texts.append(text)
        return [0.25, 0.5, 0.75]

    def analyze_image(
        self,
        prompt: str,
        image: bytes,
        *,
        media_type: str = "image/png",
    ) -> str:
        del prompt, media_type
        self.original_images.append(image)
        return "reasoned from retained original"


def _run_alembic(*arguments: str) -> None:
    subprocess.run([sys.executable, "-m", "alembic", *arguments], cwd=ROOT, check=True)


@pytest.fixture(scope="module")
def postgres_engine() -> Iterator[Engine]:
    settings = load_persistence_settings(env_file=None)
    assert str(settings.database_url).rsplit("/", 1)[-1].endswith("_test")
    _run_alembic("downgrade", "base")
    _run_alembic("upgrade", "head")
    engine = create_database_engine(settings)
    yield engine
    engine.dispose()
    _run_alembic("downgrade", "base")


@pytest.fixture(scope="module")
def minio_storage() -> MinioObjectStorage:
    storage = create_minio_storage(load_object_storage_settings(env_file=None))
    storage.ensure_bucket()
    return storage


def _image(kind: str) -> bytes:
    image = Image.new("RGB", (900, 500), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=48)
    if kind == "photograph":
        draw.rectangle((40, 40, 860, 460), fill="#a8d8ff", outline="navy", width=8)
        draw.ellipse((320, 110, 580, 370), fill="#f6c85f", outline="black", width=6)
    elif kind == "screenshot":
        draw.rectangle((40, 40, 860, 460), outline="black", width=6)
        draw.text((90, 120), "ACCOUNT TOTAL", fill="black", font=font)
        draw.text((90, 230), "EUR 12", fill="black", font=font)
    elif kind == "chart":
        draw.text((170, 30), "Quarterly Revenue", fill="black", font=font)
        draw.line((100, 420, 100, 110), fill="black", width=6)
        draw.line((100, 420, 820, 420), fill="black", width=6)
        draw.line((160, 350, 430, 260, 760, 130), fill="blue", width=12)
        draw.text((170, 430), "Q1", fill="black", font=font)
        draw.text((700, 430), "Q2", fill="black", font=font)
    elif kind == "table":
        draw.text((250, 30), "Metrics Table", fill="black", font=font)
        for x in (100, 450, 800):
            draw.line((x, 110, x, 430), fill="black", width=5)
        for y in (110, 220, 330, 430):
            draw.line((100, y, 800, y), fill="black", width=5)
        draw.text((140, 140), "Item", fill="black", font=font)
        draw.text((520, 140), "Value", fill="black", font=font)
        draw.text((140, 250), "Alpha", fill="black", font=font)
        draw.text((520, 250), "12", fill="black", font=font)
    elif kind == "blurred":
        draw.text((170, 210), "UNCLEAR EVIDENCE", fill="black", font=font)
        image = image.filter(ImageFilter.GaussianBlur(radius=35))
    else:
        raise ValueError("unsupported acceptance fixture")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _seed_upload(
    engine: Engine,
    storage: MinioObjectStorage,
    *,
    suffix: str,
    data: bytes,
    filename: str,
    media_type: str,
) -> tuple[UUID, UUID, UUID]:
    factory = create_session_factory(engine)
    with session_scope(factory) as session:
        user = UserRepository(session).create(
            email=f"phase07-{suffix}@example.test",
            display_name="Phase 07",
        )
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id,
            name=f"Phase 07 {suffix}",
        )
        uploaded = UploadService(session, storage, max_bytes=5_000_000).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title=suffix,
            original_filename=filename,
            declared_content_type=media_type,
            data=data,
        )
    return workspace.id, user.id, uploaded.version.id


def _service(
    session: object,
    storage: MinioObjectStorage,
    gateway: AcceptanceGateway,
    *,
    blur_threshold: float = 0.01,
) -> VisualAssetService:
    settings = MultimodalProcessingSettings.model_validate(
        {
            "multimodal_thumbnail_max_pixels": 256,
            "multimodal_blur_variance_threshold": blur_threshold,
            "multimodal_low_confidence_threshold": 0.5,
            "multimodal_ocr_timeout_seconds": 30,
        }
    )
    return VisualAssetService(
        session,  # type: ignore[arg-type]
        storage,
        MultimodalImageProcessor(
            gateway,  # type: ignore[arg-type]
            TesseractOcrEngine(timeout_seconds=settings.multimodal_ocr_timeout_seconds),
            settings,
        ),
        image_embedder=PerceptualImageEmbedder(),
        text_embedder=GatewayTextEmbedder(
            gateway,  # type: ignore[arg-type]
            model_version="acceptance-text-v1",
        ),
        vision_model_version="acceptance-vision-v1",
        ocr_model_version="tesseract-acceptance",
    )


def _process_uploaded(
    engine: Engine,
    storage: MinioObjectStorage,
    gateway: AcceptanceGateway,
    *,
    workspace_id: UUID,
    version_id: UUID,
    visual_type: VisualAssetType,
    blur_threshold: float = 0.01,
) -> VisualAsset:
    factory = create_session_factory(engine)
    with session_scope(factory) as session:
        return (
            _service(
                session,
                storage,
                gateway,
                blur_threshold=blur_threshold,
            )
            .process_uploaded_image(
                workspace_id=workspace_id,
                document_version_id=version_id,
                visual_type=visual_type,
            )
            .visual_asset
        )


def test_tc_7_1_photograph_description_and_original_retention(
    postgres_engine: Engine,
    minio_storage: MinioObjectStorage,
) -> None:
    original = _image("photograph")
    workspace_id, _user_id, version_id = _seed_upload(
        postgres_engine,
        minio_storage,
        suffix="photograph",
        data=original,
        filename="photograph.png",
        media_type="image/png",
    )
    gateway = AcceptanceGateway()

    visual = _process_uploaded(
        postgres_engine,
        minio_storage,
        gateway,
        workspace_id=workspace_id,
        version_id=version_id,
        visual_type=VisualAssetType.PHOTOGRAPH,
    )

    assert visual.status is VisualProcessingStatus.READY
    assert visual.vision_description == "A factual description of visible evidence."
    assert visual.thumbnail_asset_id is not None
    assert visual.image_embedding and visual.text_embedding
    assert gateway.structured_images == [original]


def test_tc_7_2_screenshot_ocr_is_searchable(
    postgres_engine: Engine,
    minio_storage: MinioObjectStorage,
) -> None:
    workspace_id, _user_id, version_id = _seed_upload(
        postgres_engine,
        minio_storage,
        suffix="screenshot",
        data=_image("screenshot"),
        filename="screenshot.png",
        media_type="image/png",
    )
    gateway = AcceptanceGateway()

    visual = _process_uploaded(
        postgres_engine,
        minio_storage,
        gateway,
        workspace_id=workspace_id,
        version_id=version_id,
        visual_type=VisualAssetType.SCREENSHOT,
    )

    assert "ACCOUNT TOTAL" in visual.ocr_text.upper()
    assert "EUR 12" in visual.ocr_text.upper()
    assert any("ACCOUNT TOTAL" in text.upper() for text in gateway.embedding_texts)


def test_tc_7_3_chart_has_title_labels_and_major_trends(
    postgres_engine: Engine,
    minio_storage: MinioObjectStorage,
) -> None:
    workspace_id, _user_id, version_id = _seed_upload(
        postgres_engine,
        minio_storage,
        suffix="chart",
        data=_image("chart"),
        filename="chart.png",
        media_type="image/png",
    )

    visual = _process_uploaded(
        postgres_engine,
        minio_storage,
        AcceptanceGateway(),
        workspace_id=workspace_id,
        version_id=version_id,
        visual_type=VisualAssetType.CHART,
    )

    assert visual.structured_output["title"] == "Quarterly Revenue"
    assert visual.structured_output["labels"] == ["Q1", "Q2", "Revenue"]
    assert visual.structured_output["major_trends"]


def test_tc_7_4_table_image_has_structured_content(
    postgres_engine: Engine,
    minio_storage: MinioObjectStorage,
) -> None:
    workspace_id, _user_id, version_id = _seed_upload(
        postgres_engine,
        minio_storage,
        suffix="table",
        data=_image("table"),
        filename="table.png",
        media_type="image/png",
    )

    visual = _process_uploaded(
        postgres_engine,
        minio_storage,
        AcceptanceGateway(),
        workspace_id=workspace_id,
        version_id=version_id,
        visual_type=VisualAssetType.TABLE,
    )

    assert "| Alpha | 12 |" in str(visual.structured_output["table_markdown"])


def test_tc_7_5_blurred_image_is_low_confidence_without_description(
    postgres_engine: Engine,
    minio_storage: MinioObjectStorage,
) -> None:
    workspace_id, _user_id, version_id = _seed_upload(
        postgres_engine,
        minio_storage,
        suffix="blurred",
        data=_image("blurred"),
        filename="blurred.png",
        media_type="image/png",
    )
    gateway = AcceptanceGateway()

    visual = _process_uploaded(
        postgres_engine,
        minio_storage,
        gateway,
        workspace_id=workspace_id,
        version_id=version_id,
        visual_type=VisualAssetType.PHOTOGRAPH,
        blur_threshold=100_000,
    )

    assert visual.status is VisualProcessingStatus.LOW_CONFIDENCE
    assert visual.vision_description is None
    assert visual.failure_reason
    assert gateway.structured_images == []


def test_tc_7_6_pdf_image_references_exact_version_and_page(
    postgres_engine: Engine,
    minio_storage: MinioObjectStorage,
) -> None:
    workspace_id, _user_id, version_id = _seed_upload(
        postgres_engine,
        minio_storage,
        suffix="pdf-image",
        data=b"%PDF-1.7\nvisual source",
        filename="visual.pdf",
        media_type="application/pdf",
    )
    image = _image("chart")
    factory = create_session_factory(postgres_engine)
    with session_scope(factory) as session:
        page = DocumentPage(
            workspace_id=workspace_id,
            document_version_id=version_id,
            page_number=3,
            raw_text="",
            normalized_text="",
            width_points=612,
            height_points=792,
            extraction_method=PageExtractionMethod.EMPTY,
            text_length=0,
            text_sha256=hashlib.sha256(b"").hexdigest(),
            parser_version="acceptance",
            page_metadata={},
        )
        session.add(page)
        session.flush()
        key = f"acceptance/{workspace_id}/page-3.png"
        minio_storage.upload(key=key, data=image, content_type="image/png")
        asset = Asset(
            workspace_id=workspace_id,
            document_version_id=version_id,
            document_page_id=page.id,
            kind=AssetKind.PAGE_IMAGE,
            object_key=key,
            media_type="image/png",
            sha256=hashlib.sha256(image).hexdigest(),
            size_bytes=len(image),
        )
        session.add(asset)
        session.flush()
        visual = (
            _service(session, minio_storage, AcceptanceGateway())
            .process_asset(
                workspace_id=workspace_id,
                asset_id=asset.id,
                visual_type=VisualAssetType.PDF_IMAGE,
            )
            .visual_asset
        )

    assert visual.document_version_id == version_id
    assert visual.document_page_id == page.id


def test_tc_7_7_duplicate_upload_does_not_repeat_processing(
    postgres_engine: Engine,
    minio_storage: MinioObjectStorage,
) -> None:
    image = _image("photograph")
    workspace_id, user_id, version_id = _seed_upload(
        postgres_engine,
        minio_storage,
        suffix="duplicate",
        data=image,
        filename="duplicate.png",
        media_type="image/png",
    )
    gateway = AcceptanceGateway()
    factory = create_session_factory(postgres_engine)
    with session_scope(factory) as session:
        service = _service(session, minio_storage, gateway)
        first = service.process_uploaded_image(
            workspace_id=workspace_id,
            document_version_id=version_id,
            visual_type=VisualAssetType.PHOTOGRAPH,
        )
        duplicate = UploadService(session, minio_storage, max_bytes=5_000_000).upload_document(
            workspace_id=workspace_id,
            user_id=user_id,
            title="Duplicate again",
            original_filename="duplicate.png",
            declared_content_type="image/png",
            data=image,
        )
        second = service.process_uploaded_image(
            workspace_id=workspace_id,
            document_version_id=duplicate.version.id,
            visual_type=VisualAssetType.PHOTOGRAPH,
        )

    assert duplicate.created is False
    assert first.visual_asset.id == second.visual_asset.id
    assert second.created is False
    assert len(gateway.structured_images) == 1


def test_tc_7_8_corrupted_image_records_failure_reason(
    postgres_engine: Engine,
    minio_storage: MinioObjectStorage,
) -> None:
    workspace_id, _user_id, version_id = _seed_upload(
        postgres_engine,
        minio_storage,
        suffix="corrupted",
        data=_image("photograph"),
        filename="valid.png",
        media_type="image/png",
    )
    invalid = b"corrupted image payload"
    factory = create_session_factory(postgres_engine)
    with session_scope(factory) as session:
        key = f"acceptance/{workspace_id}/corrupted.png"
        minio_storage.upload(key=key, data=invalid, content_type="image/png")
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
        visual = (
            _service(session, minio_storage, AcceptanceGateway())
            .process_asset(
                workspace_id=workspace_id,
                asset_id=asset.id,
                visual_type=VisualAssetType.DIAGRAM,
            )
            .visual_asset
        )

    assert visual.status is VisualProcessingStatus.FAILED
    assert "corrupted or unsupported" in (visual.failure_reason or "")
    assert visual.width_pixels is None and visual.height_pixels is None


def test_tc_7_9_model_receives_retained_original_bytes(
    postgres_engine: Engine,
    minio_storage: MinioObjectStorage,
) -> None:
    original = _image("photograph")
    workspace_id, _user_id, version_id = _seed_upload(
        postgres_engine,
        minio_storage,
        suffix="original-access",
        data=original,
        filename="original.png",
        media_type="image/png",
    )
    gateway = AcceptanceGateway()
    factory = create_session_factory(postgres_engine)
    with session_scope(factory) as session:
        service = _service(session, minio_storage, gateway)
        visual = service.process_uploaded_image(
            workspace_id=workspace_id,
            document_version_id=version_id,
            visual_type=VisualAssetType.PHOTOGRAPH,
        ).visual_asset
        response = service.analyze_original(
            workspace_id=workspace_id,
            visual_asset_id=visual.id,
            prompt="Reason from pixels",
            gateway=gateway,  # type: ignore[arg-type]
        )

    assert response == "reasoned from retained original"
    assert gateway.original_images == [original]
