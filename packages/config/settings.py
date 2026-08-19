"""Validated, lazy application settings loaded from the environment."""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import (
    AnyHttpUrl,
    Field,
    PostgresDsn,
    RedisDsn,
    SecretStr,
    StringConstraints,
    ValidationError,
    field_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return lazily loaded process settings without import-time validation."""

    return load_settings()
