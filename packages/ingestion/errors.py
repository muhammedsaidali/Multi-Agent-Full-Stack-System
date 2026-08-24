"""Controlled ingestion failures classified by retry behavior."""


class IngestionError(RuntimeError):
    """Base class for controlled ingestion failures."""


class TransientIngestionError(IngestionError):
    """A temporary provider failure that may be retried within the configured limit."""


class PermanentIngestionError(IngestionError):
    """An invalid or unrecoverable input failure that must not be retried."""


class InvalidPdfError(PermanentIngestionError):
    """A PDF cannot be safely opened or interpreted as a document."""


class InvalidImageError(PermanentIngestionError):
    """An image cannot be decoded safely or does not match its declared type."""


class OcrProviderError(TransientIngestionError):
    """The OCR provider is unavailable or failed during bounded processing."""


class VisionProviderError(TransientIngestionError):
    """The configured visual model failed during bounded processing."""


class EmbeddingProviderError(TransientIngestionError):
    """A visual or text embedding provider returned no usable vector."""


class RetrievalIndexingError(TransientIngestionError):
    """Qdrant indexing could not complete and is safe to retry."""


class ArtifactStorageError(TransientIngestionError):
    """A derived page or table asset could not be stored durably."""


class SourceStorageError(TransientIngestionError):
    """An uploaded source could not be downloaded from object storage."""


class IngestionCancelled(IngestionError):
    """Internal cooperative stop raised when a durable cancellation is observed."""
