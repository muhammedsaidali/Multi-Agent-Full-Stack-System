"""Authenticated document upload, lookup, deletion, and reindex endpoints."""

from datetime import datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.dependencies import (
    get_current_user,
    get_database_session,
    get_ingestion_max_retries,
    get_job_queue,
    get_object_storage,
    get_upload_max_bytes,
)
from packages.documents import DocumentLifecycleService, DocumentUploadFailedError
from packages.domain import (
    Asset,
    Document,
    DocumentStatus,
    EntityNotFoundError,
    UploadStatus,
    User,
    WorkspaceRole,
)
from packages.ingestion import JobQueue
from packages.storage import ObjectStorage, UploadValidationError
from packages.storage.repositories import (
    AuditEventRepository,
    DocumentRepository,
    VisualAssetRepository,
    WorkspaceRepository,
)

DocumentTitle = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class DocumentResponse(BaseModel):
    """Document lifecycle state and current immutable source metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    workspace_id: UUID
    created_by_user_id: UUID
    title: str
    source_filename: str | None
    media_type: str | None
    status: DocumentStatus
    current_version_number: int = Field(ge=0)
    current_version_id: UUID | None
    upload_status: UploadStatus | None
    size_bytes: int | None
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    """Deterministically ordered active documents in one workspace."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[DocumentResponse, ...]
    total: int = Field(ge=0)


class DocumentSubmissionResponse(BaseModel):
    """Identifiers returned after durable upload or reindex submission."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    document_id: UUID
    document_version_id: UUID
    job_id: UUID
    document_created: bool
    job_created: bool
    enqueued: bool


class VisualPreviewResponse(BaseModel):
    """Short-lived retained-image access without exposing object-storage keys."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    visual_asset_id: UUID
    asset_id: UUID
    media_type: str
    url: str
    expires_at: datetime


router = APIRouter(prefix="/documents", tags=["documents"])


def _document_response(session: Session, document: Document) -> DocumentResponse:
    try:
        version = DocumentRepository(session).get_current_version(
            workspace_id=document.workspace_id,
            document_id=document.id,
        )
    except EntityNotFoundError:
        version = None
    return DocumentResponse(
        id=document.id,
        workspace_id=document.workspace_id,
        created_by_user_id=document.created_by_user_id,
        title=document.title,
        source_filename=document.source_filename,
        media_type=document.media_type,
        status=document.status,
        current_version_number=document.current_version_number,
        current_version_id=version.id if version else None,
        upload_status=version.upload_status if version else None,
        size_bytes=version.size_bytes if version else None,
        created_at=document.created_at,
        updated_at=document.updated_at,
    )


@router.post(
    "/upload", response_model=DocumentSubmissionResponse, status_code=status.HTTP_202_ACCEPTED
)
async def upload_document(
    workspace_id: Annotated[UUID, Form()],
    title: Annotated[DocumentTitle, Form()],
    file: Annotated[UploadFile, File()],
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
    storage: Annotated[ObjectStorage, Depends(get_object_storage)],
    queue: Annotated[JobQueue, Depends(get_job_queue)],
    max_bytes: Annotated[int, Depends(get_upload_max_bytes)],
    max_retries: Annotated[int, Depends(get_ingestion_max_retries)],
) -> DocumentSubmissionResponse:
    """Accept a bounded file and return durable document, version, and job IDs."""

    data = await file.read(max_bytes + 1)
    try:
        result = DocumentLifecycleService(
            session,
            storage,
            queue,
            max_upload_bytes=max_bytes,
            max_retries=max_retries,
        ).upload(
            workspace_id=workspace_id,
            user_id=user.id,
            title=title,
            filename=file.filename or "upload",
            content_type=file.content_type or "application/octet-stream",
            data=data,
        )
    except UploadValidationError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except DocumentUploadFailedError as error:
        raise HTTPException(status_code=503, detail="Object storage is unavailable") from error
    AuditEventRepository(session).record(
        workspace_id=workspace_id,
        actor_user_id=user.id,
        action="document.upload",
        resource_type="document",
        resource_id=result.document.id,
        outcome="success",
        details={
            "document_version_id": result.version.id,
            "job_id": result.job.id,
            "document_created": result.document_created,
        },
    )
    return DocumentSubmissionResponse(
        document_id=result.document.id,
        document_version_id=result.version.id,
        job_id=result.job.id,
        document_created=result.document_created,
        job_created=result.job_created,
        enqueued=result.enqueued,
    )


@router.get("", response_model=DocumentListResponse)
def list_documents(
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> DocumentListResponse:
    """List active documents only after verifying workspace membership."""

    WorkspaceRepository(session).get_for_user(workspace_id=workspace_id, user_id=user.id)
    items = tuple(
        _document_response(session, document)
        for document in DocumentRepository(session).list(workspace_id)
    )
    return DocumentListResponse(items=items, total=len(items))


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: UUID,
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> DocumentResponse:
    """Return one active document through its authorized workspace boundary."""

    WorkspaceRepository(session).get_for_user(workspace_id=workspace_id, user_id=user.id)
    document = DocumentRepository(session).get(
        workspace_id=workspace_id,
        document_id=document_id,
    )
    return _document_response(session, document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: UUID,
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> Response:
    """Soft-delete one document after membership authorization."""

    WorkspaceRepository(session).require_role(
        workspace_id=workspace_id,
        user_id=user.id,
        minimum_role=WorkspaceRole.MEMBER,
    )
    DocumentRepository(session).soft_delete(
        workspace_id=workspace_id,
        document_id=document_id,
    )
    AuditEventRepository(session).record(
        workspace_id=workspace_id,
        actor_user_id=user.id,
        action="document.delete",
        resource_type="document",
        resource_id=document_id,
        outcome="success",
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{document_id}/reindex", response_model=DocumentSubmissionResponse)
def reindex_document(
    document_id: UUID,
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
    storage: Annotated[ObjectStorage, Depends(get_object_storage)],
    queue: Annotated[JobQueue, Depends(get_job_queue)],
    max_bytes: Annotated[int, Depends(get_upload_max_bytes)],
    max_retries: Annotated[int, Depends(get_ingestion_max_retries)],
) -> DocumentSubmissionResponse:
    """Reset and republish the active document version's durable ingestion job."""

    result = DocumentLifecycleService(
        session,
        storage,
        queue,
        max_upload_bytes=max_bytes,
        max_retries=max_retries,
    ).reindex(
        workspace_id=workspace_id,
        document_id=document_id,
        user_id=user.id,
    )
    AuditEventRepository(session).record(
        workspace_id=workspace_id,
        actor_user_id=user.id,
        action="document.reindex",
        resource_type="document",
        resource_id=result.document.id,
        outcome="success",
        details={"document_version_id": result.version.id, "job_id": result.job.id},
    )
    return DocumentSubmissionResponse(
        document_id=result.document.id,
        document_version_id=result.version.id,
        job_id=result.job.id,
        document_created=False,
        job_created=result.job_created,
        enqueued=result.enqueued,
    )


@router.get(
    "/visual-assets/{visual_asset_id}/preview",
    response_model=VisualPreviewResponse,
)
def get_visual_preview(
    visual_asset_id: UUID,
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
    storage: Annotated[ObjectStorage, Depends(get_object_storage)],
) -> VisualPreviewResponse:
    """Return a five-minute URL for one workspace-owned retained visual."""

    WorkspaceRepository(session).get_for_user(workspace_id=workspace_id, user_id=user.id)
    visual = VisualAssetRepository(session).get(
        workspace_id=workspace_id,
        visual_asset_id=visual_asset_id,
    )
    asset_id = visual.thumbnail_asset_id or visual.original_asset_id
    asset = session.scalar(
        select(Asset).where(
            Asset.workspace_id == workspace_id,
            Asset.document_version_id == visual.document_version_id,
            Asset.id == asset_id,
        )
    )
    if asset is None:
        raise EntityNotFoundError("visual preview asset")
    signed = storage.create_signed_url(asset.object_key, expires_in=timedelta(minutes=5))
    return VisualPreviewResponse(
        visual_asset_id=visual.id,
        asset_id=asset.id,
        media_type=asset.media_type,
        url=signed.url,
        expires_at=signed.expires_at,
    )


__all__ = [
    "DocumentListResponse",
    "DocumentResponse",
    "DocumentSubmissionResponse",
    "VisualPreviewResponse",
    "router",
]
