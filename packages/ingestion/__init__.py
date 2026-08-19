"""Durable asynchronous document-ingestion boundaries."""

from packages.domain import IngestionSourceNotReadyError
from packages.ingestion.celery_queue import CeleryJobQueue, create_celery_app
from packages.ingestion.errors import (
    IngestionCancelled,
    IngestionError,
    InvalidPdfError,
    OcrProviderError,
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
    OcrEngine,
    PageRenderer,
    ParsedDocument,
    ParsedPage,
    PdfDocumentParser,
    PdfiumPageRenderer,
    RenderedPage,
    SelectiveOcrDocumentParser,
    TesseractOcrEngine,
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
    "OcrEngine",
    "OcrProviderError",
    "PageRenderer",
    "ParsedDocument",
    "ParsedPage",
    "PdfDocumentParser",
    "PdfiumPageRenderer",
    "PermanentIngestionError",
    "QueueError",
    "QueueHealth",
    "QueueUnavailableError",
    "QueuedMessage",
    "RenderedPage",
    "SelectiveOcrDocumentParser",
    "StageContext",
    "SubmissionResult",
    "TesseractOcrEngine",
    "TransientIngestionError",
    "create_celery_app",
    "normalize_text",
]
