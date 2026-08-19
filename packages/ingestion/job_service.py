"""Non-blocking submission, recovery, and cancellation of durable jobs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from packages.ingestion.queue import JobQueue, QueueError
from packages.storage import SessionFactory, session_scope
from packages.storage.repositories.ingestion_jobs import IngestionJobRepository


@dataclass(frozen=True, slots=True)
class SubmissionResult:
    job_id: UUID
    created: bool
    enqueued: bool


@dataclass(frozen=True, slots=True)
class CancellationResult:
    job_id: UUID
    cancelled: bool
    queue_signalled: bool


class IngestionJobService:
    """Commit a job before broker publication so requests never run heavy work."""

    def __init__(
        self,
        session_factory: SessionFactory,
        queue: JobQueue,
        *,
        max_retries: int,
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must not be negative")
        self._session_factory = session_factory
        self._queue = queue
        self._max_attempts = max_retries + 1

    def submit(
        self,
        *,
        workspace_id: UUID,
        document_version_id: UUID,
        requested_by_user_id: UUID,
    ) -> SubmissionResult:
        """Persist first, then publish only the durable identifier."""

        try:
            with session_scope(self._session_factory) as session:
                job, created = IngestionJobRepository(session).create_or_get(
                    workspace_id=workspace_id,
                    document_version_id=document_version_id,
                    requested_by_user_id=requested_by_user_id,
                    max_attempts=self._max_attempts,
                )
                job_id = job.id
        except IntegrityError:
            with session_scope(self._session_factory) as session:
                existing = IngestionJobRepository(session).get_by_version(
                    workspace_id=workspace_id,
                    document_version_id=document_version_id,
                )
                assert existing is not None
                job_id = existing.id
                created = False
        try:
            self._queue.enqueue(job_id)
        except QueueError:
            return SubmissionResult(job_id=job_id, created=created, enqueued=False)
        return SubmissionResult(job_id=job_id, created=created, enqueued=True)

    def recover_queued(self, *, limit: int = 100) -> int:
        """Republish durable queued jobs after broker or worker recovery."""

        with session_scope(self._session_factory) as session:
            job_ids = [job.id for job in IngestionJobRepository(session).list_queued(limit=limit)]
        recovered = 0
        for job_id in job_ids:
            try:
                self._queue.enqueue(job_id)
            except QueueError:
                break
            recovered += 1
        return recovered

    def cancel(
        self,
        *,
        workspace_id: UUID,
        job_id: UUID,
        now: datetime | None = None,
    ) -> CancellationResult:
        """Persist cancellation first and send a best-effort broker revocation."""

        with session_scope(self._session_factory) as session:
            job = IngestionJobRepository(session).get(
                workspace_id=workspace_id,
                job_id=job_id,
            )
            assert job is not None
            cancelled = IngestionJobRepository(session).cancel(job, now=now)
        if not cancelled:
            return CancellationResult(job_id=job_id, cancelled=False, queue_signalled=False)
        try:
            self._queue.cancel(job_id)
        except QueueError:
            return CancellationResult(job_id=job_id, cancelled=True, queue_signalled=False)
        return CancellationResult(job_id=job_id, cancelled=True, queue_signalled=True)
