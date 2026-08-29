"""Durable-first document upload and reindex orchestration."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from packages.domain import Document, DocumentVersion, IngestionJob, WorkspaceRole
from packages.ingestion import JobQueue, QueueError
from packages.storage import ObjectStorage, UploadService
from packages.storage.repositories import (
    DocumentRepository,
    IngestionJobRepository,
    WorkspaceRepository,
)


class DocumentUploadFailedError(RuntimeError):
    """Raised when durable metadata exists but object storage rejected the file."""


@dataclass(frozen=True, slots=True)
class DocumentSubmission:
    """Durable document/version/job identifiers and publication state."""

    document: Document
    version: DocumentVersion
    job: IngestionJob
    document_created: bool
    job_created: bool
    enqueued: bool


class DocumentLifecycleService:
    """Commit document and job state before best-effort broker publication."""

    def __init__(
        self,
        session: Session,
        storage: ObjectStorage,
        queue: JobQueue,
        *,
        max_upload_bytes: int,
        max_retries: int,
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must not be negative")
        self._session = session
        self._storage = storage
        self._queue = queue
        self._max_upload_bytes = max_upload_bytes
        self._max_attempts = max_retries + 1

    def upload(
        self,
        *,
        workspace_id: UUID,
        user_id: UUID,
        title: str,
        filename: str,
        content_type: str,
        data: bytes,
    ) -> DocumentSubmission:
        """Validate/store a file, persist one job, commit, and then publish it."""

        WorkspaceRepository(self._session).require_role(
            workspace_id=workspace_id,
            user_id=user_id,
            minimum_role=WorkspaceRole.MEMBER,
        )
        result = UploadService(
            self._session,
            self._storage,
            max_bytes=self._max_upload_bytes,
        ).upload_document(
            workspace_id=workspace_id,
            user_id=user_id,
            title=title,
            original_filename=filename,
            declared_content_type=content_type,
            data=data,
        )
        if not result.uploaded:
            self._session.commit()
            raise DocumentUploadFailedError("object storage rejected the upload")
        job, job_created = IngestionJobRepository(self._session).create_or_get(
            workspace_id=workspace_id,
            document_version_id=result.version.id,
            requested_by_user_id=user_id,
            max_attempts=self._max_attempts,
        )
        self._session.commit()
        return DocumentSubmission(
            document=result.document,
            version=result.version,
            job=job,
            document_created=result.created,
            job_created=job_created,
            enqueued=self._enqueue(job.id),
        )

    def reindex(
        self,
        *,
        workspace_id: UUID,
        document_id: UUID,
        user_id: UUID,
    ) -> DocumentSubmission:
        """Reset the current version's durable job and republish after commit."""

        WorkspaceRepository(self._session).require_role(
            workspace_id=workspace_id,
            user_id=user_id,
            minimum_role=WorkspaceRole.MEMBER,
        )
        documents = DocumentRepository(self._session)
        document = documents.get(workspace_id=workspace_id, document_id=document_id)
        version = documents.get_current_version(
            workspace_id=workspace_id,
            document_id=document_id,
        )
        repository = IngestionJobRepository(self._session)
        job = repository.get_by_version(
            workspace_id=workspace_id,
            document_version_id=version.id,
            required=False,
        )
        if job is None:
            job, job_created = repository.create_or_get(
                workspace_id=workspace_id,
                document_version_id=version.id,
                requested_by_user_id=user_id,
                max_attempts=self._max_attempts,
            )
        else:
            job = repository.requeue(
                job,
                requested_by_user_id=user_id,
                max_attempts=self._max_attempts,
            )
            job_created = False
        self._session.commit()
        return DocumentSubmission(
            document=document,
            version=version,
            job=job,
            document_created=False,
            job_created=job_created,
            enqueued=self._enqueue(job.id),
        )

    def _enqueue(self, job_id: UUID) -> bool:
        try:
            self._queue.enqueue(job_id)
        except QueueError:
            return False
        return True
