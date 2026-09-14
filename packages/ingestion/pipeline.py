"""Durable, resumable, and idempotent staged ingestion execution."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from packages.domain import (
    Document,
    DocumentStatus,
    DocumentVersion,
    IngestionJob,
    IngestionJobStatus,
    IngestionStage,
    UploadStatus,
)
from packages.ingestion.errors import PermanentIngestionError, TransientIngestionError
from packages.storage import SessionFactory, session_scope

WORKER_STAGES = (
    IngestionStage.VALIDATING,
    IngestionStage.PARSING,
    IngestionStage.EXTRACTING,
    IngestionStage.CHUNKING,
    IngestionStage.EMBEDDING,
    IngestionStage.INDEXING,
)
STAGE_PROGRESS = {
    IngestionStage.VALIDATING: 10,
    IngestionStage.PARSING: 25,
    IngestionStage.EXTRACTING: 40,
    IngestionStage.CHUNKING: 60,
    IngestionStage.EMBEDDING: 75,
    IngestionStage.INDEXING: 90,
}
TERMINAL_STATUSES = {
    IngestionJobStatus.COMPLETED,
    IngestionJobStatus.FAILED,
    IngestionJobStatus.CANCELLED,
}


@dataclass(frozen=True, slots=True)
class StageContext:
    job_id: UUID
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    attempt_number: int


@dataclass(frozen=True, slots=True)
class IngestionOutcome:
    job_id: UUID
    status: IngestionJobStatus
    stage: IngestionStage
    progress_percent: int
    attempt_count: int


StageHandler = Callable[[StageContext], None]


def _no_op_stage(_context: StageContext) -> None:
    """Retain orchestration behavior while parsing work remains phase-deferred."""


class IngestionPipeline:
    """Run durable stages with cooperative cancellation and bounded retries."""

    def __init__(
        self,
        session_factory: SessionFactory,
        handlers: Mapping[IngestionStage, StageHandler] | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        configured = handlers or {}
        self._session_factory = session_factory
        self._handlers = {stage: configured.get(stage, _no_op_stage) for stage in WORKER_STAGES}
        self._clock = clock or (lambda: datetime.now(UTC))

    def run(self, job_id: UUID) -> IngestionOutcome:
        """Process or resume one delivery, returning terminal states idempotently."""

        started, start_index = self._start_attempt(job_id)
        if start_index is None:
            return started
        for stage in WORKER_STAGES[start_index:]:
            context = self._begin_stage(job_id, stage)
            if context is None:
                return self._read_outcome(job_id)
            try:
                self._handlers[stage](context)
            except TransientIngestionError as error:
                outcome, exhausted = self._record_transient(job_id, error)
                if exhausted:
                    return outcome
                raise
            except PermanentIngestionError as error:
                return self._mark_failed(
                    job_id,
                    code="permanent_failure",
                    message=_controlled_message(error),
                )
            except Exception:
                return self._mark_failed(
                    job_id,
                    code="unexpected_failure",
                    message="unexpected processing failure",
                )
        return self._mark_completed(job_id)

    def _start_attempt(self, job_id: UUID) -> tuple[IngestionOutcome, int | None]:
        with session_scope(self._session_factory) as session:
            job = session.get(IngestionJob, job_id)
            if job is None:
                raise PermanentIngestionError("ingestion job was not found")
            if job.status in TERMINAL_STATUSES:
                return _outcome(job), None
            if job.attempt_count >= job.max_attempts:
                now = self._clock()
                job.status = IngestionJobStatus.FAILED
                job.stage = IngestionStage.FAILED
                job.failure_code = "retry_exhausted"
                job.last_error = "retry limit exhausted"
                job.completed_at = now
                job.heartbeat_at = now
                self._set_document_status(
                    session,
                    job,
                    DocumentStatus.FAILED,
                    UploadStatus.FAILED,
                )
                session.flush()
                return _outcome(job), None
            job.attempt_count += 1
            job.status = IngestionJobStatus.RUNNING
            self._set_document_status(
                session, job, DocumentStatus.PROCESSING, UploadStatus.PROCESSING
            )
            job.started_at = job.started_at or self._clock()
            job.heartbeat_at = self._clock()
            job.failure_code = None
            job.last_error = None
            session.flush()
            if job.stage in WORKER_STAGES:
                return _outcome(job), WORKER_STAGES.index(job.stage)
            return _outcome(job), 0

    def _begin_stage(self, job_id: UUID, stage: IngestionStage) -> StageContext | None:
        with session_scope(self._session_factory) as session:
            job = session.get(IngestionJob, job_id)
            if job is None:
                raise PermanentIngestionError("ingestion job was not found")
            if job.status is IngestionJobStatus.CANCELLED:
                return None
            job.status = IngestionJobStatus.RUNNING
            job.stage = stage
            job.progress_percent = STAGE_PROGRESS[stage]
            job.heartbeat_at = self._clock()
            session.flush()
            return StageContext(
                job_id=job.id,
                workspace_id=job.workspace_id,
                document_id=job.document_id,
                document_version_id=job.document_version_id,
                attempt_number=job.attempt_count,
            )

    def _record_transient(
        self,
        job_id: UUID,
        error: TransientIngestionError,
    ) -> tuple[IngestionOutcome, bool]:
        with session_scope(self._session_factory) as session:
            job = session.get(IngestionJob, job_id)
            if job is None:
                raise PermanentIngestionError("ingestion job was not found")
            job.last_error = _controlled_message(error)
            job.heartbeat_at = self._clock()
            exhausted = job.attempt_count >= job.max_attempts
            if exhausted:
                job.status = IngestionJobStatus.FAILED
                job.stage = IngestionStage.FAILED
                job.failure_code = "retry_exhausted"
                job.completed_at = self._clock()
                self._set_document_status(
                    session,
                    job,
                    DocumentStatus.FAILED,
                    UploadStatus.FAILED,
                )
            else:
                job.status = IngestionJobStatus.QUEUED
                job.failure_code = "transient_failure"
            session.flush()
            return _outcome(job), exhausted

    def _mark_failed(self, job_id: UUID, *, code: str, message: str) -> IngestionOutcome:
        with session_scope(self._session_factory) as session:
            job = session.get(IngestionJob, job_id)
            if job is None:
                raise PermanentIngestionError("ingestion job was not found")
            if job.status is IngestionJobStatus.CANCELLED:
                return _outcome(job)
            now = self._clock()
            job.status = IngestionJobStatus.FAILED
            job.stage = IngestionStage.FAILED
            job.failure_code = code
            job.last_error = message
            job.completed_at = now
            job.heartbeat_at = now
            self._set_document_status(session, job, DocumentStatus.FAILED, UploadStatus.FAILED)
            session.flush()
            return _outcome(job)

    def _mark_completed(self, job_id: UUID) -> IngestionOutcome:
        with session_scope(self._session_factory) as session:
            job = session.get(IngestionJob, job_id)
            if job is None:
                raise PermanentIngestionError("ingestion job was not found")
            if job.status is IngestionJobStatus.CANCELLED:
                return _outcome(job)
            now = self._clock()
            job.status = IngestionJobStatus.COMPLETED
            job.stage = IngestionStage.COMPLETED
            job.progress_percent = 100
            job.failure_code = None
            job.last_error = None
            job.completed_at = now
            job.heartbeat_at = now
            self._set_document_status(session, job, DocumentStatus.READY, UploadStatus.READY)
            session.flush()
            return _outcome(job)

    @staticmethod
    def _set_document_status(
        session: Session,
        job: IngestionJob,
        document_status: DocumentStatus,
        upload_status: UploadStatus,
    ) -> None:
        document = session.get(Document, job.document_id)
        version = session.get(DocumentVersion, job.document_version_id)
        if document is not None:
            document.status = document_status
        if version is not None:
            version.upload_status = upload_status

    def _read_outcome(self, job_id: UUID) -> IngestionOutcome:
        with session_scope(self._session_factory) as session:
            job = session.get(IngestionJob, job_id)
            if job is None:
                raise PermanentIngestionError("ingestion job was not found")
            return _outcome(job)


def _controlled_message(error: Exception) -> str:
    message = str(error).strip() or "controlled ingestion failure"
    return message[:1000]


def _outcome(job: IngestionJob) -> IngestionOutcome:
    return IngestionOutcome(
        job_id=job.id,
        status=job.status,
        stage=job.stage,
        progress_percent=job.progress_percent,
        attempt_count=job.attempt_count,
    )
