"""Authenticated ingestion status and durable cancellation endpoints."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from apps.api.dependencies import get_current_user, get_database_session, get_job_queue
from packages.domain import IngestionJob, IngestionJobStatus, IngestionStage, User, WorkspaceRole
from packages.ingestion import JobQueue, QueueError
from packages.storage.repositories import (
    AuditEventRepository,
    IngestionJobRepository,
    WorkspaceRepository,
)


class IngestionJobResponse(BaseModel):
    """Client-safe durable progress without raw exception or provider details."""

    model_config = ConfigDict(extra="forbid", from_attributes=True, frozen=True)

    id: UUID
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    requested_by_user_id: UUID
    status: IngestionJobStatus
    stage: IngestionStage
    progress_percent: int = Field(ge=0, le=100)
    attempt_count: int = Field(ge=0)
    max_attempts: int = Field(gt=0)
    failure_code: str | None
    cancel_requested_at: datetime | None
    heartbeat_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class IngestionCancellationResponse(BaseModel):
    """Authoritative database cancellation and best-effort broker outcome."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    job: IngestionJobResponse
    cancelled: bool
    queue_signalled: bool


router = APIRouter(prefix="/ingestion-jobs", tags=["ingestion jobs"])


def _job_response(job: IngestionJob) -> IngestionJobResponse:
    return IngestionJobResponse.model_validate(job)


@router.get("/{job_id}", response_model=IngestionJobResponse)
def get_ingestion_job(
    job_id: UUID,
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> IngestionJobResponse:
    """Return one job only after verifying workspace membership."""

    WorkspaceRepository(session).get_for_user(workspace_id=workspace_id, user_id=user.id)
    job = IngestionJobRepository(session).get(workspace_id=workspace_id, job_id=job_id)
    assert job is not None
    return _job_response(job)


@router.post("/{job_id}/cancel", response_model=IngestionCancellationResponse)
def cancel_ingestion_job(
    job_id: UUID,
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
    queue: Annotated[JobQueue, Depends(get_job_queue)],
) -> IngestionCancellationResponse:
    """Commit cancellation before issuing a best-effort queue revocation."""

    WorkspaceRepository(session).require_role(
        workspace_id=workspace_id,
        user_id=user.id,
        minimum_role=WorkspaceRole.MEMBER,
    )
    repository = IngestionJobRepository(session)
    job = repository.get(workspace_id=workspace_id, job_id=job_id)
    assert job is not None
    cancelled = repository.cancel(job)
    AuditEventRepository(session).record(
        workspace_id=workspace_id,
        actor_user_id=user.id,
        action="ingestion.cancel",
        resource_type="ingestion_job",
        resource_id=job.id,
        outcome="success",
        details={"state_changed": cancelled},
    )
    session.commit()
    queue_signalled = False
    if cancelled:
        try:
            queue.cancel(job.id)
        except QueueError:
            pass
        else:
            queue_signalled = True
    return IngestionCancellationResponse(
        job=_job_response(job),
        cancelled=cancelled,
        queue_signalled=queue_signalled,
    )


__all__ = ["IngestionCancellationResponse", "IngestionJobResponse", "router"]
