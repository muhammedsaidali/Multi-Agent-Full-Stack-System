"""Relational evidence projection into the tenant-filtered vector index."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.domain import (
    Document,
    DocumentChildChunk,
    DocumentPage,
    DocumentVersion,
    EntityNotFoundError,
    UploadStatus,
    User,
    VisualAsset,
    VisualProcessingStatus,
    WorkspaceMember,
)
from packages.retrieval.contracts import EvidenceModality, RetrievalPayload, SparseVectorValues


class DenseEvidenceEncoder(Protocol):
    """Create versioned dense text representations for stored evidence."""

    @property
    def model_version(self) -> str: ...

    def embed(self, text: str) -> list[float]: ...


class SparseEvidenceEncoder(Protocol):
    """Create versioned sparse lexical representations for stored evidence."""

    @property
    def model_version(self) -> str: ...

    def embed(self, text: str) -> SparseVectorValues: ...


class EvidenceVectorStore(Protocol):
    """Minimal idempotent vector-store boundary needed by the indexer."""

    def ensure_collection(self) -> None: ...

    def delete_document_version(self, *, workspace_id: UUID, document_version_id: UUID) -> None: ...

    def upsert(
        self,
        payload: RetrievalPayload,
        *,
        text_dense: list[float] | None = None,
        image_dense: list[float] | None = None,
        sparse: SparseVectorValues | None = None,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class EvidenceIndexingResult:
    """Counts from one complete document-version projection."""

    document_version_id: UUID
    text_points: int
    visual_points: int


class EvidenceIndexingService:
    """Rebuild one version's complete text and visual Qdrant projection."""

    def __init__(
        self,
        session: Session,
        store: EvidenceVectorStore,
        *,
        dense_encoder: DenseEvidenceEncoder,
        sparse_encoder: SparseEvidenceEncoder,
    ) -> None:
        self._session = session
        self._store = store
        self._dense_encoder = dense_encoder
        self._sparse_encoder = sparse_encoder

    def index_version(
        self,
        *,
        workspace_id: UUID,
        document_version_id: UUID,
    ) -> EvidenceIndexingResult:
        """Replace stale points with the current durable evidence graph."""

        version = self._session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.workspace_id == workspace_id,
                DocumentVersion.id == document_version_id,
            )
        )
        if version is None:
            raise EntityNotFoundError("document version")
        document = self._session.scalar(
            select(Document).where(
                Document.workspace_id == workspace_id,
                Document.id == version.document_id,
            )
        )
        if document is None:
            raise EntityNotFoundError("document")
        authorized_user_ids = tuple(
            self._session.scalars(
                select(WorkspaceMember.user_id)
                .join(User, User.id == WorkspaceMember.user_id)
                .where(
                    WorkspaceMember.workspace_id == workspace_id,
                    User.is_active.is_(True),
                )
                .order_by(WorkspaceMember.user_id)
            )
        )
        if not authorized_user_ids:
            raise ValueError("workspace has no active authorized members")
        deleted = document.deleted_at is not None or version.upload_status is UploadStatus.DELETED

        self._store.ensure_collection()
        self._store.delete_document_version(
            workspace_id=workspace_id,
            document_version_id=document_version_id,
        )

        text_count = 0
        text_rows = self._session.execute(
            select(DocumentChildChunk, DocumentPage)
            .join(
                DocumentPage,
                (DocumentPage.workspace_id == DocumentChildChunk.workspace_id)
                & (DocumentPage.document_version_id == DocumentChildChunk.document_version_id)
                & (DocumentPage.id == DocumentChildChunk.document_page_id),
            )
            .where(
                DocumentChildChunk.workspace_id == workspace_id,
                DocumentChildChunk.document_version_id == document_version_id,
            )
            .order_by(DocumentPage.page_number, DocumentChildChunk.ordinal, DocumentChildChunk.id)
        )
        for child, page in text_rows:
            payload = RetrievalPayload(
                point_id=child.id,
                authorized_user_ids=authorized_user_ids,
                workspace_id=workspace_id,
                document_id=document.id,
                document_version_id=version.id,
                document_page_id=page.id,
                page_number=page.page_number,
                evidence_id=child.id,
                parent_id=child.parent_chunk_id,
                child_chunk_id=child.id,
                modality=EvidenceModality.TEXT,
                stable_id=child.stable_id,
                content=child.content,
                token_count=_token_count(child.content),
                embedding_model_version=self._dense_encoder.model_version,
                deleted=deleted,
            )
            self._store.upsert(
                payload,
                text_dense=self._dense_encoder.embed(child.content),
                sparse=self._sparse_encoder.embed(child.content),
            )
            text_count += 1

        visual_count = 0
        visual_rows = self._session.execute(
            select(VisualAsset, DocumentPage.page_number)
            .outerjoin(
                DocumentPage,
                (DocumentPage.workspace_id == VisualAsset.workspace_id)
                & (DocumentPage.document_version_id == VisualAsset.document_version_id)
                & (DocumentPage.id == VisualAsset.document_page_id),
            )
            .where(
                VisualAsset.workspace_id == workspace_id,
                VisualAsset.document_version_id == document_version_id,
                VisualAsset.status.in_(
                    (VisualProcessingStatus.READY, VisualProcessingStatus.LOW_CONFIDENCE)
                ),
                VisualAsset.image_embedding.is_not(None),
            )
            .order_by(DocumentPage.page_number.nulls_last(), VisualAsset.id)
        )
        for visual, page_number in visual_rows:
            content = _visual_content(visual)
            if not content or visual.image_embedding is None:
                continue
            model_version = (
                visual.text_embedding_model_version
                or visual.image_embedding_model_version
                or visual.processor_version
            )
            payload = RetrievalPayload(
                point_id=visual.id,
                authorized_user_ids=authorized_user_ids,
                workspace_id=workspace_id,
                document_id=document.id,
                document_version_id=version.id,
                document_page_id=visual.document_page_id,
                page_number=page_number,
                evidence_id=visual.id,
                parent_id=visual.id,
                visual_asset_id=visual.id,
                modality=EvidenceModality.VISUAL,
                stable_id=f"visual-{visual.id}",
                content=content,
                token_count=_token_count(content),
                embedding_model_version=model_version,
                deleted=deleted,
            )
            self._store.upsert(
                payload,
                text_dense=visual.text_embedding,
                image_dense=visual.image_embedding,
                sparse=self._sparse_encoder.embed(content),
            )
            visual_count += 1

        return EvidenceIndexingResult(
            document_version_id=document_version_id,
            text_points=text_count,
            visual_points=visual_count,
        )


def _visual_content(visual: VisualAsset) -> str:
    parts = [
        value.strip()
        for value in (visual.vision_description, visual.ocr_text)
        if value and value.strip()
    ]
    return "\n".join(dict.fromkeys(parts))


def _token_count(content: str) -> int:
    return max(1, len(content.split()))
