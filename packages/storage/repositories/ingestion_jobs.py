"""Workspace-scoped persistence for durable asynchronous ingestion jobs."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.domain import (
    EntityNotFoundError,
    IngestionJob,
    IngestionJobStatus,
    IngestionSourceNotReadyError,
    IngestionStage,
    UploadStatus,
    WorkspaceAccessError,
    WorkspaceMember,
)
from packages.domain.models import DocumentVersion


class IngestionJobRepository:
    """Create and update jobs without crossing workspace boundaries."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create_or_get(
        self,
        *,
        workspace_id: UUID,
        document_version_id: UUID,
        requested_by_user_id: UUID,
        max_attempts: int,
    ) -> tuple[IngestionJob, bool]:
        """Return one job per exact workspace-owned document version."""

        existing = self.get_by_version(
            workspace_id=workspace_id,
            document_version_id=document_version_id,
            required=False,
        )
        if existing is not None:
            return existing, False
        membership = self._session.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == requested_by_user_id,
            )
        )
        if membership is None:
            raise WorkspaceAccessError
        version = self._session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.workspace_id == workspace_id,
                DocumentVersion.id == document_version_id,
            )
        )
        if version is None:
            raise EntityNotFoundError("document version")
        if version.upload_status is not UploadStatus.UPLOADED:
            raise IngestionSourceNotReadyError("document version is not uploaded")
        job = IngestionJob(
            workspace_id=workspace_id,
            document_id=version.document_id,
            document_version_id=version.id,
            requested_by_user_id=requested_by_user_id,
            status=IngestionJobStatus.QUEUED,
            stage=IngestionStage.QUEUED,
            progress_percent=0,
            attempt_count=0,
            max_attempts=max_attempts,
        )
        self._session.add(job)
        self._session.flush()
        return job, True

    def get(
        self,
        *,
        workspace_id: UUID,
        job_id: UUID,
        required: bool = True,
    ) -> IngestionJob | None:
        job = self._session.scalar(
            select(IngestionJob).where(
                IngestionJob.workspace_id == workspace_id,
                IngestionJob.id == job_id,
            )
        )
        if job is None and required:
            raise EntityNotFoundError("ingestion job")
        return job

    def get_by_version(
        self,
        *,
        workspace_id: UUID,
        document_version_id: UUID,
        required: bool = True,
    ) -> IngestionJob | None:
        job = self._session.scalar(
            select(IngestionJob).where(
                IngestionJob.workspace_id == workspace_id,
                IngestionJob.document_version_id == document_version_id,
            )
        )
        if job is None and required:
            raise EntityNotFoundError("ingestion job")
        return job

    def list_queued(self, *, limit: int = 100) -> list[IngestionJob]:
        if limit <= 0:
            raise ValueError("limit must be positive")
        return list(
            self._session.scalars(
                select(IngestionJob)
                .where(IngestionJob.status == IngestionJobStatus.QUEUED)
                .order_by(IngestionJob.created_at, IngestionJob.id)
                .limit(limit)
            )
        )

    def cancel(self, job: IngestionJob, *, now: datetime | None = None) -> bool:
        """Persist cancellation unless the job has already reached a terminal state."""

        if job.status in {IngestionJobStatus.COMPLETED, IngestionJobStatus.FAILED}:
            return False
        if job.status is IngestionJobStatus.CANCELLED:
            return True
        cancelled_at = now or datetime.now(UTC)
        job.cancel_requested_at = cancelled_at
        job.status = IngestionJobStatus.CANCELLED
        job.stage = IngestionStage.CANCELLED
        job.completed_at = cancelled_at
        self._session.flush()
        return True

    def requeue(
        self,
        job: IngestionJob,
        *,
        requested_by_user_id: UUID,
        max_attempts: int,
    ) -> IngestionJob:
        """Reset an existing version job for an explicit reindex request."""

        membership = self._session.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == job.workspace_id,
                WorkspaceMember.user_id == requested_by_user_id,
            )
        )
        if membership is None:
            raise WorkspaceAccessError
        job.requested_by_user_id = requested_by_user_id
        job.status = IngestionJobStatus.QUEUED
        job.stage = IngestionStage.QUEUED
        job.progress_percent = 0
        job.attempt_count = 0
        job.max_attempts = max_attempts
        job.failure_code = None
        job.last_error = None
        job.cancel_requested_at = None
        job.heartbeat_at = None
        job.started_at = None
        job.completed_at = None
        self._session.flush()
        return job
