"""Validated, lazy application settings loaded from the environment."""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Self

from pydantic import (
    AnyHttpUrl,
    Field,
    PostgresDsn,
    RedisDsn,
    SecretStr,
    StringConstraints,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
QdrantName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=255,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
    ),
]


class AppEnvironment(StrEnum):
    """Supported runtime environments."""

    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LogLevel(StrEnum):
    """Supported application log levels."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class ConfigurationError(RuntimeError):
    """Raised when application configuration cannot be validated."""


class PersistenceSettings(BaseSettings):
    """Database-only settings usable by migrations and application startup."""

    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    database_url: PostgresDsn = PostgresDsn(
        "postgresql+psycopg://multi_agent@127.0.0.1:5432/multi_agent"
    )
    database_pool_size: Annotated[int, Field(gt=0)] = 5
    database_pool_timeout_seconds: Annotated[float, Field(gt=0)] = 30.0
    database_echo: bool = False

    @field_validator("database_url")
    @classmethod
    def require_psycopg_driver(cls, value: PostgresDsn) -> PostgresDsn:
        """Reject URLs that would bypass the installed synchronous driver."""

        if value.scheme != "postgresql+psycopg":
            raise ValueError("database URL must use the postgresql+psycopg scheme")
        return value


class Settings(PersistenceSettings):
    """Typed configuration for the application, persistence, and model gateway."""

    app_env: AppEnvironment = AppEnvironment.DEVELOPMENT
    log_level: LogLevel = LogLevel.INFO
    ollama_base_url: AnyHttpUrl
    ollama_text_model: NonEmptyText
    ollama_vision_model: NonEmptyText
    ollama_embedding_model: NonEmptyText
    ollama_context_limit: Annotated[int, Field(gt=0)]
    ollama_request_timeout_seconds: Annotated[float, Field(gt=0)]
    ollama_max_retries: Annotated[int, Field(ge=0, le=10)]
    groq_api_key: SecretStr | None = None
    groq_base_url: AnyHttpUrl = AnyHttpUrl("https://api.groq.com/openai/v1")
    groq_text_model: NonEmptyText = "openai/gpt-oss-20b"
    groq_request_timeout_seconds: Annotated[float, Field(gt=0)] = 60.0
    groq_max_retries: Annotated[int, Field(ge=0, le=10)] = 2


class ObjectStorageSettings(BaseSettings):
    """Object-storage settings loadable without database or model configuration."""

    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    storage_endpoint: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:9000")
    storage_access_key: NonEmptyText
    storage_secret_key: SecretStr
    storage_bucket: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=3,
            max_length=63,
            pattern=r"^[a-z0-9][a-z0-9.-]*[a-z0-9]$",
        ),
    ] = "multi-agent-files"
    storage_signed_url_expiry_seconds: Annotated[int, Field(gt=0, le=86400)] = 900
    upload_max_bytes: Annotated[int, Field(gt=0)] = 26_214_400


class IngestionSettings(BaseSettings):
    """Queue settings loadable without model or object-storage credentials."""

    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    redis_url: RedisDsn = RedisDsn("redis://127.0.0.1:6379/0")
    ingestion_queue_name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=100,
            pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$",
        ),
    ] = "ingestion"
    ingestion_max_retries: Annotated[int, Field(ge=0, le=10)] = 3
    ingestion_retry_backoff_seconds: Annotated[float, Field(gt=0, le=3600)] = 2.0
    ingestion_visibility_timeout_seconds: Annotated[int, Field(gt=0)] = 3600
    ingestion_worker_health_timeout_seconds: Annotated[float, Field(gt=0, le=30)] = 1.0


class DocumentProcessingSettings(BaseSettings):
    """Parser, selective-OCR, and parent-child chunking configuration."""

    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    document_parser_version: NonEmptyText = "pdf-v1"
    document_chunker_version: NonEmptyText = "parent-child-v1"
    document_ocr_min_text_characters: Annotated[int, Field(gt=0)] = 40
    document_ocr_languages: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=3,
            max_length=100,
            pattern=r"^[A-Za-z0-9_+.-]+$",
        ),
    ] = "eng"
    document_ocr_timeout_seconds: Annotated[float, Field(gt=0, le=600)] = 120.0
    document_pdf_render_dpi: Annotated[int, Field(ge=72, le=600)] = 150
    document_parent_chunk_max_characters: Annotated[int, Field(gt=0)] = 2000
    document_child_chunk_max_characters: Annotated[int, Field(gt=0)] = 800
    document_child_chunk_overlap_characters: Annotated[int, Field(ge=0)] = 100

    @field_validator("document_child_chunk_max_characters")
    @classmethod
    def require_child_within_parent(cls, value: int, info: ValidationInfo) -> int:
        """Keep every configured child within one parent boundary."""

        parent_limit = info.data.get("document_parent_chunk_max_characters")
        if isinstance(parent_limit, int) and value > parent_limit:
            raise ValueError("child chunk limit must not exceed parent chunk limit")
        return value

    @field_validator("document_child_chunk_overlap_characters")
    @classmethod
    def require_overlap_below_child_limit(cls, value: int, info: ValidationInfo) -> int:
        """Ensure overlap cannot consume an entire child chunk."""

        child_limit = info.data.get("document_child_chunk_max_characters")
        if isinstance(child_limit, int) and value >= child_limit:
            raise ValueError("child chunk overlap must be smaller than child chunk limit")
        return value


class MultimodalProcessingSettings(BaseSettings):
    """Bounded image validation, thumbnail, OCR, and confidence settings."""

    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    multimodal_processing_enabled: bool = False
    multimodal_processor_version: NonEmptyText = "multimodal-v1"
    multimodal_thumbnail_max_pixels: Annotated[int, Field(ge=64, le=4096)] = 512
    multimodal_image_max_pixels: Annotated[int, Field(gt=0, le=200_000_000)] = 40_000_000
    multimodal_blur_variance_threshold: Annotated[float, Field(gt=0)] = 18.0
    multimodal_low_confidence_threshold: Annotated[float, Field(ge=0, le=1)] = 0.55
    multimodal_ocr_languages: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=3,
            max_length=100,
            pattern=r"^[A-Za-z0-9_+.-]+$",
        ),
    ] = "eng"
    multimodal_ocr_timeout_seconds: Annotated[float, Field(gt=0, le=600)] = 120.0


class RetrievalSettings(BaseSettings):
    """Qdrant collection, vector, fusion, and context-selection settings."""

    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    qdrant_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:6333")
    qdrant_api_key: SecretStr | None = None
    qdrant_collection_name: QdrantName = "multi_agent_evidence"
    qdrant_text_dense_vector_name: QdrantName = "text_dense"
    qdrant_image_dense_vector_name: QdrantName = "image_dense"
    qdrant_sparse_vector_name: QdrantName = "text_sparse"
    qdrant_text_dense_vector_size: Annotated[int, Field(gt=0, le=65_536)] = 768
    qdrant_image_dense_vector_size: Annotated[int, Field(gt=0, le=65_536)] = 64
    qdrant_request_timeout_seconds: Annotated[float, Field(gt=0, le=600)] = 30.0
    retrieval_indexing_enabled: bool = False
    retrieval_candidate_pool_size: Annotated[int, Field(ge=5, le=1000)] = 20
    retrieval_fused_candidate_limit: Annotated[int, Field(ge=1, le=1000)] = 20
    retrieval_rrf_rank_constant: Annotated[int, Field(gt=0, le=10_000)] = 60
    retrieval_sparse_hash_buckets: Annotated[int, Field(ge=1024, le=2_147_483_647)] = 1_048_576
    retrieval_context_budget: Annotated[int, Field(gt=0, le=1_000_000)] = 6000
    retrieval_min_relevance_score: Annotated[float, Field(ge=0, le=1)] = 0.2

    @model_validator(mode="after")
    def require_distinct_vector_names(self) -> Self:
        """Prevent ambiguous dense/sparse vector selection in one collection."""

        names = {
            self.qdrant_text_dense_vector_name,
            self.qdrant_image_dense_vector_name,
            self.qdrant_sparse_vector_name,
        }
        if len(names) != 3:
            raise ValueError("Qdrant vector names must be distinct")
        return self


class GroundedGenerationSettings(BaseSettings):
    """Bounded repair policy for document-only answer generation."""

    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    grounded_generation_max_attempts: Annotated[int, Field(ge=1, le=3)] = 2


class ConversationMemorySettings(BaseSettings):
    """Bounded prompt budgets for isolated persistent conversation memory."""

    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    conversation_memory_context_budget: Annotated[int, Field(ge=128, le=32768)] = 2048
    conversation_memory_recent_messages: Annotated[int, Field(ge=1, le=50)] = 6
    conversation_summary_budget: Annotated[int, Field(ge=32, le=4096)] = 512

    @field_validator("conversation_summary_budget")
    @classmethod
    def require_summary_within_memory_budget(cls, value: int, info: ValidationInfo) -> int:
        """Reserve prompt space for recent messages and the current query."""

        memory_budget = info.data.get("conversation_memory_context_budget")
        if isinstance(memory_budget, int) and value >= memory_budget:
            raise ValueError("conversation summary budget must be smaller than memory budget")
        return value


class AgentGraphSettings(BaseSettings):
    """Hard execution limits for bounded, resumable agent orchestration."""

    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    agent_graph_version: NonEmptyText = "agent-graph-v1"
    agent_graph_max_retrieval_attempts: Annotated[int, Field(ge=1, le=2)] = 2
    agent_graph_max_synthesis_revisions: Annotated[int, Field(ge=0, le=1)] = 1
    agent_graph_max_subqueries: Annotated[int, Field(ge=1, le=5)] = 5
    agent_graph_max_tool_calls: Annotated[int, Field(ge=1, le=12)] = 12
    agent_graph_timeout_seconds: Annotated[float, Field(gt=0, le=3600)] = 120.0


def _configuration_details(error: ValidationError) -> str:
    details: list[str] = []
    for item in error.errors(include_url=False):
        location = ".".join(str(part).upper() for part in item["loc"])
        details.append(f"{location}: {item['msg']}")
    return "; ".join(details)


def load_settings(*, env_file: str | Path | None = ".env") -> Settings:
    """Load settings or raise one stable, application-facing error."""

    try:
        # Pydantic's synthesized subclass signature omits BaseSettings source arguments.
        return Settings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as error:
        details = _configuration_details(error)
        raise ConfigurationError(f"Invalid application configuration: {details}") from error


def load_persistence_settings(*, env_file: str | Path | None = ".env") -> PersistenceSettings:
    """Load database settings without requiring unrelated service configuration."""

    try:
        return PersistenceSettings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as error:
        details = _configuration_details(error)
        raise ConfigurationError(f"Invalid persistence configuration: {details}") from error


def load_object_storage_settings(*, env_file: str | Path | None = ".env") -> ObjectStorageSettings:
    """Load object-storage settings without unrelated service requirements."""

    try:
        return ObjectStorageSettings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as error:
        details = _configuration_details(error)
        raise ConfigurationError(f"Invalid object-storage configuration: {details}") from error


def load_ingestion_settings(*, env_file: str | Path | None = ".env") -> IngestionSettings:
    """Load queue settings without requiring unrelated service configuration."""

    try:
        return IngestionSettings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as error:
        details = _configuration_details(error)
        raise ConfigurationError(f"Invalid ingestion configuration: {details}") from error


def load_document_processing_settings(
    *,
    env_file: str | Path | None = ".env",
) -> DocumentProcessingSettings:
    """Load parser/chunker settings without unrelated service configuration."""

    try:
        return DocumentProcessingSettings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as error:
        details = _configuration_details(error)
        raise ConfigurationError(f"Invalid document-processing configuration: {details}") from error


def load_multimodal_processing_settings(
    *,
    env_file: str | Path | None = ".env",
) -> MultimodalProcessingSettings:
    """Load visual-processing settings without unrelated service credentials."""

    try:
        return MultimodalProcessingSettings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as error:
        details = _configuration_details(error)
        raise ConfigurationError(f"Invalid multimodal configuration: {details}") from error


def load_retrieval_settings(*, env_file: str | Path | None = ".env") -> RetrievalSettings:
    """Load retrieval settings without unrelated service credentials."""

    try:
        return RetrievalSettings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as error:
        details = _configuration_details(error)
        raise ConfigurationError(f"Invalid retrieval configuration: {details}") from error


def load_grounded_generation_settings(
    *,
    env_file: str | Path | None = ".env",
) -> GroundedGenerationSettings:
    """Load grounded-generation limits without unrelated service credentials."""

    try:
        return GroundedGenerationSettings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as error:
        details = _configuration_details(error)
        raise ConfigurationError(f"Invalid grounded-generation configuration: {details}") from error


def load_conversation_memory_settings(
    *,
    env_file: str | Path | None = ".env",
) -> ConversationMemorySettings:
    """Load conversation-memory limits without unrelated service credentials."""

    try:
        return ConversationMemorySettings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as error:
        details = _configuration_details(error)
        raise ConfigurationError(f"Invalid conversation-memory configuration: {details}") from error


def load_agent_graph_settings(
    *,
    env_file: str | Path | None = ".env",
) -> AgentGraphSettings:
    """Load graph limits without requiring model, storage, or queue credentials."""

    try:
        return AgentGraphSettings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as error:
        details = _configuration_details(error)
        raise ConfigurationError(f"Invalid agent-graph configuration: {details}") from error


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return lazily loaded process settings without import-time validation."""

    return load_settings()
