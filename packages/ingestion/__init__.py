"""Durable asynchronous document-ingestion boundaries."""

from packages.domain import IngestionSourceNotReadyError
from packages.ingestion.artifact_service import (
    DocumentArtifactService,
    PreparedAsset,
)
from packages.ingestion.celery_queue import CeleryJobQueue, create_celery_app
from packages.ingestion.chunking import (
    ChunkedDocument,
    DocumentChunker,
    ParentChildDocumentChunker,
    PreparedChildChunk,
    PreparedParentChunk,
)
from packages.ingestion.embeddings import (
    GatewayTextEmbedder,
    ImageEmbedder,
    PerceptualImageEmbedder,
    TextEmbedder,
)
from packages.ingestion.errors import (
    ArtifactStorageError,
    EmbeddingProviderError,
    IngestionCancelled,
    IngestionError,
    InvalidImageError,
    InvalidPdfError,
    OcrProviderError,
    PermanentIngestionError,
    RetrievalIndexingError,
    SourceStorageError,
    TransientIngestionError,
    VisionProviderError,
)
from packages.ingestion.job_service import (
    CancellationResult,
    IngestionJobService,
    SubmissionResult,
)
from packages.ingestion.multimodal import (
    MultimodalImageProcessor,
    PreparedVisual,
    VisionAnalysis,
)
from packages.ingestion.multimodal_stages import MultimodalProcessingStageHandlers
from packages.ingestion.parsers import (
    DocumentParser,
    DocumentParseRequest,
    ExtractedPageImage,
    ExtractedTable,
    OcrEngine,
    PageImageExtractor,
    PageRenderer,
    ParsedDocument,
    ParsedPage,
    PdfDocumentParser,
    PdfiumPageRenderer,
    PdfPageImageExtractor,
    PdfPlumberTableExtractor,
    RenderedPage,
    SelectiveOcrDocumentParser,
    TableExtractor,
    TesseractOcrEngine,
    normalize_text,
)
from packages.ingestion.pipeline import (
    IngestionOutcome,
    IngestionPipeline,
    StageContext,
)
from packages.ingestion.processing import DocumentProcessingStageHandlers
from packages.ingestion.queue import (
    InMemoryJobQueue,
    JobQueue,
    QueuedMessage,
    QueueError,
    QueueHealth,
    QueueUnavailableError,
)
from packages.ingestion.retrieval_stages import RetrievalIndexingStageHandlers
from packages.ingestion.visual_service import VisualAssetService, VisualProcessingResult

__all__ = [
    "ArtifactStorageError",
    "CancellationResult",
    "CeleryJobQueue",
    "ChunkedDocument",
    "DocumentArtifactService",
    "DocumentChunker",
    "DocumentParseRequest",
    "DocumentParser",
    "DocumentProcessingStageHandlers",
    "EmbeddingProviderError",
    "ExtractedPageImage",
    "ExtractedTable",
    "GatewayTextEmbedder",
    "ImageEmbedder",
    "InMemoryJobQueue",
    "IngestionCancelled",
    "IngestionError",
    "IngestionJobService",
    "IngestionOutcome",
    "IngestionPipeline",
    "IngestionSourceNotReadyError",
    "InvalidImageError",
    "InvalidPdfError",
    "JobQueue",
    "MultimodalImageProcessor",
    "MultimodalProcessingStageHandlers",
    "OcrEngine",
    "OcrProviderError",
    "PageImageExtractor",
    "PageRenderer",
    "ParentChildDocumentChunker",
    "ParsedDocument",
    "ParsedPage",
    "PdfDocumentParser",
    "PdfPageImageExtractor",
    "PdfPlumberTableExtractor",
    "PdfiumPageRenderer",
    "PerceptualImageEmbedder",
    "PermanentIngestionError",
    "PreparedAsset",
    "PreparedChildChunk",
    "PreparedParentChunk",
    "PreparedVisual",
    "QueueError",
    "QueueHealth",
    "QueueUnavailableError",
    "QueuedMessage",
    "RenderedPage",
    "RetrievalIndexingError",
    "RetrievalIndexingStageHandlers",
    "SelectiveOcrDocumentParser",
    "SourceStorageError",
    "StageContext",
    "SubmissionResult",
    "TableExtractor",
    "TesseractOcrEngine",
    "TextEmbedder",
    "TransientIngestionError",
    "VisionAnalysis",
    "VisionProviderError",
    "VisualAssetService",
    "VisualProcessingResult",
    "create_celery_app",
    "normalize_text",
]
