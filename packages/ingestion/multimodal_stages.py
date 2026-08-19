"""Worker-stage integration for uploaded images and retained PDF visuals."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.domain import (
    Asset,
    AssetKind,
    DocumentPage,
    DocumentVersion,
    IngestionStage,
    VisualAssetType,
)
from packages.ingestion.errors import PermanentIngestionError
from packages.ingestion.pipeline import StageContext, StageHandler
from packages.ingestion.visual_service import VisualAssetService
from packages.storage import SessionFactory, session_scope

VisualServiceFactory = Callable[[Session], VisualAssetService]


class MultimodalProcessingStageHandlers:
    """Enrich retained visuals in the durable ingestion embedding stage."""

    def __init__(
        self,
        session_factory: SessionFactory,
        service_factory: VisualServiceFactory,
    ) -> None:
        self._session_factory = session_factory
        self._service_factory = service_factory

    def as_mapping(self) -> Mapping[IngestionStage, StageHandler]:
        return {IngestionStage.EMBEDDING: self.embed}

    def embed(self, context: StageContext) -> None:
        with session_scope(self._session_factory) as session:
            version = session.scalar(
                select(DocumentVersion).where(
                    DocumentVersion.workspace_id == context.workspace_id,
                    DocumentVersion.document_id == context.document_id,
                    DocumentVersion.id == context.document_version_id,
                )
            )
            if version is None:
                raise PermanentIngestionError("document version was not found")
            service = self._service_factory(session)
            if (version.media_type or "").startswith("image/"):
                service.process_uploaded_image(
                    workspace_id=context.workspace_id,
                    document_version_id=context.document_version_id,
                    visual_type=VisualAssetType.PHOTOGRAPH,
                )
                return
            assets = tuple(
                session.scalars(
                    select(Asset)
                    .join(
                        DocumentPage,
                        (DocumentPage.workspace_id == Asset.workspace_id)
                        & (DocumentPage.document_version_id == Asset.document_version_id)
                        & (DocumentPage.id == Asset.document_page_id),
                    )
                    .where(
                        Asset.workspace_id == context.workspace_id,
                        Asset.document_version_id == context.document_version_id,
                        Asset.kind.in_((AssetKind.PAGE_IMAGE, AssetKind.FIGURE)),
                        Asset.media_type.like("image/%"),
                    )
                    .order_by(DocumentPage.page_number, Asset.id)
                )
            )
            for asset in assets:
                service.process_asset(
                    workspace_id=context.workspace_id,
                    asset_id=asset.id,
                    visual_type=VisualAssetType.PDF_IMAGE,
                )
