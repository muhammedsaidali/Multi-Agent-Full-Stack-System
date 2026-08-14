"""Validated, lazy application settings loaded from the environment."""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import AnyHttpUrl, Field, StringConstraints, ValidationError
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


class Settings(BaseSettings):
    """Typed configuration for the application and local model gateway."""

    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    app_env: AppEnvironment = AppEnvironment.DEVELOPMENT
    log_level: LogLevel = LogLevel.INFO
    ollama_base_url: AnyHttpUrl
    ollama_text_model: NonEmptyText
    ollama_vision_model: NonEmptyText
    ollama_embedding_model: NonEmptyText
    ollama_context_limit: Annotated[int, Field(gt=0)]
    ollama_request_timeout_seconds: Annotated[float, Field(gt=0)]
    ollama_max_retries: Annotated[int, Field(ge=0, le=10)]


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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return lazily loaded process settings without import-time validation."""

    return load_settings()
