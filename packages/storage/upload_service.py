"""Transactional coordination of validation, persistence, and object storage."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.domain import Document, DocumentVersion, UploadStatus
from packages.storage.object_storage import ObjectStorage, ObjectStorageError
from packages.storage.repositories import DocumentRepository
from packages.storage.upload_validation import generate_object_key, validate_upload


@dataclass(frozen=True, slots=True)
class UploadResult:
    """Durable outcome of one accepted upload request."""

    document: Document
    version: DocumentVersion
    created: bool
    uploaded: bool


class UploadService:
    """Keep database state consistent with object-storage outcomes."""

    def __init__(self, session: Session, storage: ObjectStorage, *, max_bytes: int) -> None:
        self._session = session
        self._storage = storage
        self._max_bytes = max_bytes

    def upload_document(
        self,
        *,
        workspace_id: UUID,
        user_id: UUID,
        title: str,
        original_filename: str,
        declared_content_type: str,
        data: bytes,
    ) -> UploadResult:
        """Validate, deduplicate, persist, and store one original file."""

        validated = validate_upload(
            data=data,
            original_filename=original_filename,
            declared_content_type=declared_content_type,
            max_bytes=self._max_bytes,
        )
        existing = self._session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.workspace_id == workspace_id,
                DocumentVersion.sha256 == validated.sha256,
            )
        )
        if existing is not None:
            document = DocumentRepository(self._session).get(
                workspace_id=workspace_id,
                document_id=existing.document_id,
                include_deleted=True,
            )
            return UploadResult(
                document=document,
                version=existing,
                created=False,
                uploaded=existing.upload_status is UploadStatus.UPLOADED,
            )

        document = DocumentRepository(self._session).create(
            workspace_id=workspace_id,
            created_by_user_id=user_id,
            title=title,
            source_filename=validated.original_filename,
            media_type=validated.media_type,
        )
        key = generate_object_key(
            workspace_id=workspace_id,
            document_id=document.id,
            sha256=validated.sha256,
            canonical_extension=validated.canonical_extension,
        )
        version = DocumentVersion(
            workspace_id=workspace_id,
            document_id=document.id,
            version_number=1,
            object_key=key,
            original_filename=validated.original_filename,
            media_type=validated.media_type,
            sha256=validated.sha256,
            size_bytes=validated.size_bytes,
            upload_status=UploadStatus.PENDING,
        )
        self._session.add(version)
        self._session.flush()
        try:
            self._storage.upload(
                key=key,
                data=validated.data,
                content_type=validated.media_type,
            )
        except ObjectStorageError:
            version.upload_status = UploadStatus.FAILED
            self._session.flush()
            return UploadResult(document=document, version=version, created=True, uploaded=False)

        version.upload_status = UploadStatus.UPLOADED
        document.current_version_number = 1
        self._session.flush()
        return UploadResult(document=document, version=version, created=True, uploaded=True)
