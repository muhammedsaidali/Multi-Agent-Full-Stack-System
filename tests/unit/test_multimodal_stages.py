"""Phase 07 durable worker-stage routing tests."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Iterator
from dataclasses import dataclass, field
from sqlite3 import Connection as SQLiteConnection
from uuid import UUID, uuid4

import pytest
from PIL import Image
from sqlalchemy import Engine, create_engine, event

from packages.domain import (
    Asset,
    AssetKind,
    Base,
    DocumentPage,
    PageExtractionMethod,
    VisualAssetType,
)
from packages.ingestion import (
    MultimodalProcessingStageHandlers,
    PermanentIngestionError,
    StageContext,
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


@dataclass
class RecordingService:
    uploaded: list[tuple[UUID, UUID, VisualAssetType]] = field(default_factory=list)
    assets: list[tuple[UUID, UUID, VisualAssetType]] = field(default_factory=list)

    def process_uploaded_image(
        self,
        *,
        workspace_id: UUID,
        document_version_id: UUID,
        visual_type: VisualAssetType,
    ) -> None:
        self.uploaded.append((workspace_id, document_version_id, visual_type))

    def process_asset(
        self,
        *,
        workspace_id: UUID,
        asset_id: UUID,
        visual_type: VisualAssetType,
    ) -> None:
        self.assets.append((workspace_id, asset_id, visual_type))


def _png() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (32, 32), "blue").save(output, format="PNG")
    return output.getvalue()


def _seed_version(
    engine: Engine,
    storage: InMemoryObjectStorage,
    *,
    filename: str,
    media_type: str,
    data: bytes,
) -> StageContext:
    factory = create_session_factory(engine)
    with session_scope(factory) as session:
        user = UserRepository(session).create(
            email=f"{filename}@example.test",
            display_name="Worker",
        )
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id,
            name=filename,
        )
        uploaded = UploadService(session, storage, max_bytes=1_000_000).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title=filename,
            original_filename=filename,
            declared_content_type=media_type,
            data=data,
        )
    return StageContext(
        job_id=uuid4(),
        workspace_id=workspace.id,
        document_id=uploaded.document.id,
        document_version_id=uploaded.version.id,
        attempt_number=1,
    )


def test_uploaded_image_routes_through_the_source_visual_path(database_engine: Engine) -> None:
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test")
    context = _seed_version(
        database_engine,
        storage,
        filename="photo.png",
        media_type="image/png",
        data=_png(),
    )
    recording = RecordingService()
    handlers = MultimodalProcessingStageHandlers(
        create_session_factory(database_engine),
        lambda _session: recording,  # type: ignore[arg-type,return-value]
    )

    handlers.embed(context)

    assert recording.uploaded == [
        (context.workspace_id, context.document_version_id, VisualAssetType.PHOTOGRAPH)
    ]
    assert recording.assets == []


def test_pdf_routes_each_retained_page_image_with_exact_asset_identity(
    database_engine: Engine,
) -> None:
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test")
    context = _seed_version(
        database_engine,
        storage,
        filename="source.pdf",
        media_type="application/pdf",
        data=b"%PDF-1.7\nsource",
    )
    factory = create_session_factory(database_engine)
    image = _png()
    asset_ids: list[UUID] = []
    with session_scope(factory) as session:
        for page_number in (1, 2):
            page = DocumentPage(
                workspace_id=context.workspace_id,
                document_version_id=context.document_version_id,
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
            asset = Asset(
                workspace_id=context.workspace_id,
                document_version_id=context.document_version_id,
                document_page_id=page.id,
                kind=AssetKind.PAGE_IMAGE,
                object_key=f"pages/{page_number}.png",
                media_type="image/png",
                sha256=hashlib.sha256(image + bytes([page_number])).hexdigest(),
                size_bytes=len(image),
            )
            session.add(asset)
            session.flush()
            asset_ids.append(asset.id)

    recording = RecordingService()
    handlers = MultimodalProcessingStageHandlers(
        factory,
        lambda _session: recording,  # type: ignore[arg-type,return-value]
    )

    handlers.embed(context)

    assert [asset_id for _workspace, asset_id, _kind in recording.assets] == asset_ids
    assert all(kind is VisualAssetType.PDF_IMAGE for _workspace, _asset, kind in recording.assets)
    assert recording.uploaded == []


def test_missing_document_version_is_a_controlled_permanent_failure(
    database_engine: Engine,
) -> None:
    handlers = MultimodalProcessingStageHandlers(
        create_session_factory(database_engine),
        lambda _session: RecordingService(),  # type: ignore[arg-type,return-value]
    )
    context = StageContext(
        job_id=uuid4(),
        workspace_id=uuid4(),
        document_id=uuid4(),
        document_version_id=uuid4(),
        attempt_number=1,
    )

    with pytest.raises(PermanentIngestionError, match="document version"):
        handlers.embed(context)
