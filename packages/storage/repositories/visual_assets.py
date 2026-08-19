"""Workspace-scoped persistence queries for enriched visual evidence."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.domain import EntityNotFoundError, VisualAsset, VisualProcessingStatus

REUSABLE_STATUSES = (
    VisualProcessingStatus.READY,
    VisualProcessingStatus.LOW_CONFIDENCE,
    VisualProcessingStatus.UNREADABLE,
)


class VisualAssetRepository:
    """Keep visual evidence queries inside an explicit tenant boundary."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, *, workspace_id: UUID, visual_asset_id: UUID) -> VisualAsset:
        visual = self._session.scalar(
            select(VisualAsset).where(
                VisualAsset.workspace_id == workspace_id,
                VisualAsset.id == visual_asset_id,
            )
        )
        if visual is None:
            raise EntityNotFoundError("visual asset")
        return visual

    def find_by_original(
        self,
        *,
        workspace_id: UUID,
        original_asset_id: UUID,
    ) -> VisualAsset | None:
        return self._session.scalar(
            select(VisualAsset).where(
                VisualAsset.workspace_id == workspace_id,
                VisualAsset.original_asset_id == original_asset_id,
            )
        )

    def find_reusable_by_hash(
        self,
        *,
        workspace_id: UUID,
        sha256: str,
    ) -> VisualAsset | None:
        return self._session.scalar(
            select(VisualAsset)
            .where(
                VisualAsset.workspace_id == workspace_id,
                VisualAsset.sha256 == sha256,
                VisualAsset.status.in_(REUSABLE_STATUSES),
                VisualAsset.image_embedding.is_not(None),
                VisualAsset.text_embedding.is_not(None),
            )
            .order_by(VisualAsset.created_at, VisualAsset.id)
            .limit(1)
        )

    def add(self, visual: VisualAsset) -> VisualAsset:
        self._session.add(visual)
        self._session.flush()
        return visual
