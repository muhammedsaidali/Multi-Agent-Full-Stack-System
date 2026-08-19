"""Durable asynchronous document-ingestion boundaries."""

from packages.domain import IngestionSourceNotReadyError
from packages.ingestion.celery_queue import CeleryJobQueue, create_celery_app
from packages.ingestion.errors import (
    IngestionCancelled,
    IngestionError,
    PermanentIngestionError,
    TransientIngestionError,
)
from packages.ingestion.job_service import (
    CancellationResult,
    IngestionJobService,
    SubmissionResult,
)
from packages.ingestion.queue import (
    InMemoryJobQueue,
    JobQueue,
    QueuedMessage,
    QueueError,
    QueueHealth,
    QueueUnavailableError,
)

__all__ = [
    "CancellationResult",
    "CeleryJobQueue",
    "InMemoryJobQueue",
    "IngestionCancelled",
    "IngestionError",
    "IngestionJobService",
    "IngestionSourceNotReadyError",
    "JobQueue",
    "PermanentIngestionError",
    "QueueError",
    "QueueHealth",
    "QueueUnavailableError",
    "QueuedMessage",
    "SubmissionResult",
    "TransientIngestionError",
    "create_celery_app",
]
