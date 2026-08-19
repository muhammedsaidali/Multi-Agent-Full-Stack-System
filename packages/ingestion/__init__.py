"""Durable asynchronous document-ingestion boundaries."""

from packages.domain import IngestionSourceNotReadyError
from packages.ingestion.celery_queue import CeleryJobQueue, create_celery_app
from packages.ingestion.errors import (
    IngestionCancelled,
    IngestionError,
    InvalidPdfError,
    PermanentIngestionError,
    TransientIngestionError,
)
from packages.ingestion.job_service import (
    CancellationResult,
    IngestionJobService,
    SubmissionResult,
)
from packages.ingestion.parsers import (
    DocumentParser,
    DocumentParseRequest,
    ParsedDocument,
    ParsedPage,
    PdfDocumentParser,
    normalize_text,
)
from packages.ingestion.pipeline import (
    IngestionOutcome,
    IngestionPipeline,
    StageContext,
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
    "DocumentParseRequest",
    "DocumentParser",
    "InMemoryJobQueue",
    "IngestionCancelled",
    "IngestionError",
    "IngestionJobService",
    "IngestionOutcome",
    "IngestionPipeline",
    "IngestionSourceNotReadyError",
    "InvalidPdfError",
    "JobQueue",
    "ParsedDocument",
    "ParsedPage",
    "PdfDocumentParser",
    "PermanentIngestionError",
    "QueueError",
    "QueueHealth",
    "QueueUnavailableError",
    "QueuedMessage",
    "StageContext",
    "SubmissionResult",
    "TransientIngestionError",
    "create_celery_app",
    "normalize_text",
]
