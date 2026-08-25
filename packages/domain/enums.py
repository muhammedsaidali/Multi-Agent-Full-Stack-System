"""Stable values persisted by the relational domain model."""

from enum import StrEnum


class WorkspaceRole(StrEnum):
    """A user's authority within one workspace."""

    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


class DocumentStatus(StrEnum):
    """The lifecycle of an uploaded document."""

    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class UploadStatus(StrEnum):
    """The durable object-storage lifecycle of a document version."""

    PENDING = "pending"
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
    DELETED = "deleted"


class AssetKind(StrEnum):
    """The role of one retained binary asset."""

    SOURCE = "source"
    PAGE_IMAGE = "page_image"
    FIGURE = "figure"
    TABLE = "table"
    THUMBNAIL = "thumbnail"
    OTHER = "other"


class VisualAssetType(StrEnum):
    """The processing path selected for one retained visual."""

    PHOTOGRAPH = "photograph"
    SCREENSHOT = "screenshot"
    CHART = "chart"
    TABLE = "table"
    DIAGRAM = "diagram"
    PDF_IMAGE = "pdf_image"


class VisualProcessingStatus(StrEnum):
    """The confidence-aware outcome of visual enrichment."""

    PENDING = "pending"
    READY = "ready"
    LOW_CONFIDENCE = "low_confidence"
    UNREADABLE = "unreadable"
    FAILED = "failed"


class PageExtractionMethod(StrEnum):
    """How the canonical text for one document page was obtained."""

    TEXT = "text"
    OCR = "ocr"
    EMPTY = "empty"


class IngestionJobStatus(StrEnum):
    """The durable state of a document ingestion job."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class IngestionStage(StrEnum):
    """The latest durable worker stage reached by an ingestion job."""

    QUEUED = "queued"
    VALIDATING = "validating"
    PARSING = "parsing"
    EXTRACTING = "extracting"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    INDEXING = "indexing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class MessageRole(StrEnum):
    """The author role of a persisted conversation message."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class AgentRunStatus(StrEnum):
    """The lifecycle of one agent graph run."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AgentStepStatus(StrEnum):
    """The lifecycle of one durable step within an agent run."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class RetrievalEventDecision(StrEnum):
    """Why one measured retrieval returned or withheld evidence."""

    ACCEPTED = "accepted"
    EMPTY = "empty"
    LOW_CONFIDENCE = "low_confidence"
    BUDGET_EXHAUSTED = "budget_exhausted"
