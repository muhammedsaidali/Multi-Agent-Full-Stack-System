"""Transactional orchestration for retained and searchable visual evidence."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.domain import (
    Asset,
    AssetKind,
    DocumentVersion,
    EntityNotFoundError,
    VisualAsset,
    VisualAssetType,
    VisualProcessingStatus,
)
from packages.ingestion.embeddings import ImageEmbedder, TextEmbedder
from packages.ingestion.errors import ArtifactStorageError, InvalidImageError
from packages.ingestion.multimodal import MultimodalImageProcessor, PreparedVisual
from packages.models import ModelGateway
from packages.storage.object_storage import ObjectStorage, ObjectStorageError
from packages.storage.repositories.visual_assets import VisualAssetRepository


@dataclass(frozen=True, slots=True)
class VisualProcessingResult:
    visual_asset: VisualAsset
    created: bool
    enrichment_reused: bool


class VisualAssetService:
    """Process each unique image once while retaining every source occurrence."""

    def __init__(
        self,
        session: Session,
        storage: ObjectStorage,
        processor: MultimodalImageProcessor,
        *,
        image_embedder: ImageEmbedder,
        text_embedder: TextEmbedder,
        vision_model_version: str,
        ocr_model_version: str,
    ) -> None:
        if not vision_model_version.strip() or not ocr_model_version.strip():
            raise ValueError("processing model versions must not be blank")
        self._session = session
        self._storage = storage
        self._processor = processor
        self._image_embedder = image_embedder
        self._text_embedder = text_embedder
        self._vision_model_version = vision_model_version.strip()
        self._ocr_model_version = ocr_model_version.strip()
        self._repository = VisualAssetRepository(session)

    def process_uploaded_image(
        self,
        *,
        workspace_id: UUID,
        document_version_id: UUID,
        visual_type: VisualAssetType,
    ) -> VisualProcessingResult:
        """Create a retained source asset for one uploaded image and enrich it."""

        version = self._get_version(
            workspace_id=workspace_id,
            document_version_id=document_version_id,
        )
        if not version.object_key or not (version.media_type or "").startswith("image/"):
            raise InvalidImageError("document version is not a retained image")
        original = self._session.scalar(
            select(Asset).where(
                Asset.workspace_id == workspace_id,
                Asset.document_version_id == document_version_id,
                Asset.object_key == version.object_key,
                Asset.kind == AssetKind.SOURCE,
            )
        )
        if original is None:
            original = Asset(
                workspace_id=workspace_id,
                document_version_id=document_version_id,
                document_page_id=None,
                kind=AssetKind.SOURCE,
                object_key=version.object_key,
                media_type=version.media_type or "application/octet-stream",
                sha256=version.sha256,
                size_bytes=version.size_bytes,
            )
            self._session.add(original)
            self._session.flush()
        return self.process_asset(
            workspace_id=workspace_id,
            asset_id=original.id,
            visual_type=visual_type,
        )

    def process_asset(
        self,
        *,
        workspace_id: UUID,
        asset_id: UUID,
        visual_type: VisualAssetType,
    ) -> VisualProcessingResult:
        """Enrich one retained image asset or reuse a matching content hash."""

        original = self._session.scalar(
            select(Asset).where(Asset.workspace_id == workspace_id, Asset.id == asset_id)
        )
        if original is None:
            raise EntityNotFoundError("asset")
        if not original.media_type.startswith("image/"):
            raise InvalidImageError("asset is not an image")
        existing = self._repository.find_by_original(
            workspace_id=workspace_id,
            original_asset_id=original.id,
        )
        if existing is not None:
            return VisualProcessingResult(existing, created=False, enrichment_reused=False)

        reusable = self._repository.find_reusable_by_hash(
            workspace_id=workspace_id,
            sha256=original.sha256,
        )
        if reusable is not None:
            return VisualProcessingResult(
                self._copy_reusable(original=original, reusable=reusable),
                created=True,
                enrichment_reused=True,
            )

        try:
            image_bytes = self._storage.download(original.object_key)
        except ObjectStorageError as error:
            raise ArtifactStorageError("original visual asset is unavailable") from error
        try:
            prepared = self._processor.process(
                image_bytes,
                media_type=original.media_type,
                visual_type=visual_type,
            )
        except InvalidImageError as error:
            failed = self._failed_record(
                original=original,
                visual_type=visual_type,
                reason=str(error),
            )
            return VisualProcessingResult(failed, created=True, enrichment_reused=False)
        if prepared.sha256 != original.sha256:
            failed = self._failed_record(
                original=original,
                visual_type=visual_type,
                reason="stored image does not match its retained content hash",
            )
            return VisualProcessingResult(failed, created=True, enrichment_reused=False)

        image_embedding = self._image_embedder.embed(prepared.original_bytes)
        text_embedding = self._text_embedder.embed(_searchable_text(prepared))
        thumbnail = self._store_thumbnail(original=original, prepared=prepared)
        visual = VisualAsset(
            workspace_id=original.workspace_id,
            document_version_id=original.document_version_id,
            document_page_id=original.document_page_id,
            original_asset_id=original.id,
            thumbnail_asset_id=thumbnail.id,
            visual_type=prepared.visual_type,
            status=prepared.status,
            sha256=prepared.sha256,
            media_type=prepared.media_type,
            width_pixels=prepared.width_pixels,
            height_pixels=prepared.height_pixels,
            ocr_text=prepared.ocr_text,
            vision_description=prepared.vision_description,
            structured_output=prepared.structured_output,
            confidence=prepared.confidence,
            image_embedding=image_embedding,
            text_embedding=text_embedding,
            processor_version=prepared.processor_version,
            vision_model_version=self._vision_model_version,
            ocr_model_version=self._ocr_model_version,
            image_embedding_model_version=self._image_embedder.model_version,
            text_embedding_model_version=self._text_embedder.model_version,
            failure_reason=prepared.failure_reason,
        )
        return VisualProcessingResult(
            self._repository.add(visual),
            created=True,
            enrichment_reused=False,
        )

    def analyze_original(
        self,
        *,
        workspace_id: UUID,
        visual_asset_id: UUID,
        prompt: str,
        gateway: ModelGateway,
    ) -> str:
        """Send the retained original bytes, not only its caption, to a vision model."""

        visual = self._repository.get(
            workspace_id=workspace_id,
            visual_asset_id=visual_asset_id,
        )
        original = self._session.scalar(
            select(Asset).where(
                Asset.workspace_id == workspace_id,
                Asset.id == visual.original_asset_id,
            )
        )
        if original is None:
            raise EntityNotFoundError("original asset")
        try:
            image = self._storage.download(original.object_key)
        except ObjectStorageError as error:
            raise ArtifactStorageError("original visual asset is unavailable") from error
        return gateway.analyze_image(prompt, image, media_type=original.media_type)

    def _copy_reusable(self, *, original: Asset, reusable: VisualAsset) -> VisualAsset:
        if reusable.thumbnail_asset_id is None:
            raise EntityNotFoundError("reusable thumbnail asset")
        reusable_thumbnail = self._session.get(Asset, reusable.thumbnail_asset_id)
        if reusable_thumbnail is None:
            raise EntityNotFoundError("reusable thumbnail asset")
        try:
            thumbnail_bytes = self._storage.download(reusable_thumbnail.object_key)
        except ObjectStorageError as error:
            raise ArtifactStorageError("reusable thumbnail is unavailable") from error
        thumbnail = self._store_thumbnail_bytes(
            original=original,
            data=thumbnail_bytes,
            sha256=reusable_thumbnail.sha256,
        )
        visual = VisualAsset(
            workspace_id=original.workspace_id,
            document_version_id=original.document_version_id,
            document_page_id=original.document_page_id,
            original_asset_id=original.id,
            thumbnail_asset_id=thumbnail.id,
            visual_type=reusable.visual_type,
            status=reusable.status,
            sha256=original.sha256,
            media_type=original.media_type,
            width_pixels=reusable.width_pixels,
            height_pixels=reusable.height_pixels,
            ocr_text=reusable.ocr_text,
            vision_description=reusable.vision_description,
            structured_output=reusable.structured_output,
            confidence=reusable.confidence,
            image_embedding=reusable.image_embedding,
            text_embedding=reusable.text_embedding,
            processor_version=reusable.processor_version,
            vision_model_version=reusable.vision_model_version,
            ocr_model_version=reusable.ocr_model_version,
            image_embedding_model_version=reusable.image_embedding_model_version,
            text_embedding_model_version=reusable.text_embedding_model_version,
            failure_reason=reusable.failure_reason,
        )
        return self._repository.add(visual)

    def _failed_record(
        self,
        *,
        original: Asset,
        visual_type: VisualAssetType,
        reason: str,
    ) -> VisualAsset:
        visual = VisualAsset(
            workspace_id=original.workspace_id,
            document_version_id=original.document_version_id,
            document_page_id=original.document_page_id,
            original_asset_id=original.id,
            thumbnail_asset_id=None,
            visual_type=visual_type,
            status=VisualProcessingStatus.FAILED,
            sha256=original.sha256,
            media_type=original.media_type,
            width_pixels=None,
            height_pixels=None,
            ocr_text="",
            vision_description=None,
            structured_output={},
            confidence=None,
            image_embedding=None,
            text_embedding=None,
            processor_version=self._processor.processor_version,
            vision_model_version=self._vision_model_version,
            ocr_model_version=self._ocr_model_version,
            image_embedding_model_version=self._image_embedder.model_version,
            text_embedding_model_version=self._text_embedder.model_version,
            failure_reason=(reason.strip() or "invalid image")[:1000],
        )
        return self._repository.add(visual)

    def _store_thumbnail(self, *, original: Asset, prepared: PreparedVisual) -> Asset:
        return self._store_thumbnail_bytes(
            original=original,
            data=prepared.thumbnail_bytes,
            sha256=prepared.thumbnail_sha256,
        )

    def _store_thumbnail_bytes(self, *, original: Asset, data: bytes, sha256: str) -> Asset:
        version = self._get_version(
            workspace_id=original.workspace_id,
            document_version_id=original.document_version_id,
        )
        key = (
            f"workspaces/{original.workspace_id}/documents/{version.document_id}/"
            f"versions/{version.id}/visuals/{original.sha256[:2]}/"
            f"{original.sha256}-thumbnail.png"
        )
        existing = self._session.scalar(
            select(Asset).where(
                Asset.workspace_id == original.workspace_id,
                Asset.document_version_id == original.document_version_id,
                Asset.object_key == key,
                Asset.kind == AssetKind.THUMBNAIL,
            )
        )
        if existing is not None:
            return existing
        try:
            stored = self._storage.upload(key=key, data=data, content_type="image/png")
        except ObjectStorageError as error:
            raise ArtifactStorageError("thumbnail storage failed") from error
        thumbnail = Asset(
            workspace_id=original.workspace_id,
            document_version_id=original.document_version_id,
            document_page_id=original.document_page_id,
            kind=AssetKind.THUMBNAIL,
            object_key=stored.key,
            media_type=stored.content_type,
            sha256=sha256,
            size_bytes=stored.size_bytes,
        )
        self._session.add(thumbnail)
        self._session.flush()
        return thumbnail

    def _get_version(self, *, workspace_id: UUID, document_version_id: UUID) -> DocumentVersion:
        version = self._session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.workspace_id == workspace_id,
                DocumentVersion.id == document_version_id,
            )
        )
        if version is None:
            raise EntityNotFoundError("document version")
        return version


def _searchable_text(prepared: PreparedVisual) -> str:
    values = [
        prepared.vision_description or "",
        prepared.ocr_text,
        str(prepared.structured_output.get("title") or ""),
        _list_text(prepared.structured_output.get("labels")),
        _list_text(prepared.structured_output.get("major_trends")),
        str(prepared.structured_output.get("table_markdown") or ""),
    ]
    searchable = "\n".join(value.strip() for value in values if value.strip())
    if searchable:
        return searchable
    return f"{prepared.visual_type.value} {prepared.status.value} visual evidence"


def _list_text(value: object) -> str:
    if not isinstance(value, list):
        return ""
    return " ".join(str(item) for item in value)
