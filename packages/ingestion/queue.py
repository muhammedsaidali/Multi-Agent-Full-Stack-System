"""Provider-neutral job-queue contract and deterministic test adapter."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, runtime_checkable
from uuid import UUID


class QueueError(RuntimeError):
    """Base class for controlled queue failures."""


class QueueUnavailableError(QueueError):
    """Raised when a queue operation cannot reach its provider."""


@dataclass(frozen=True, slots=True)
class QueuedMessage:
    """Provider-neutral evidence that a durable job was submitted."""

    job_id: UUID
    message_id: str
    queued_at: datetime


@dataclass(frozen=True, slots=True)
class QueueHealth:
    """Broker/worker readiness without provider-specific response details."""

    healthy: bool
    worker_names: tuple[str, ...]


@runtime_checkable
class JobQueue(Protocol):
    """Operations required by job submission, cancellation, and readiness."""

    def enqueue(self, job_id: UUID) -> QueuedMessage: ...

    def cancel(self, job_id: UUID) -> None: ...

    def health(self) -> QueueHealth: ...


class InMemoryJobQueue:
    """Deterministic queue that retains duplicate deliveries for worker tests."""

    def __init__(
        self,
        *,
        available: bool = True,
        worker_names: tuple[str, ...] = ("memory-worker",),
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.available = available
        self.worker_names = worker_names
        self.enqueued: list[UUID] = []
        self.cancelled: set[UUID] = set()
        self._clock = clock or (lambda: datetime.now(UTC))

    def enqueue(self, job_id: UUID) -> QueuedMessage:
        if not self.available:
            raise QueueUnavailableError("job queue is unavailable")
        self.enqueued.append(job_id)
        return QueuedMessage(
            job_id=job_id,
            message_id=str(job_id),
            queued_at=self._clock(),
        )

    def cancel(self, job_id: UUID) -> None:
        if not self.available:
            raise QueueUnavailableError("job queue is unavailable")
        self.cancelled.add(job_id)

    def health(self) -> QueueHealth:
        return QueueHealth(
            healthy=self.available and bool(self.worker_names),
            worker_names=self.worker_names if self.available else (),
        )
