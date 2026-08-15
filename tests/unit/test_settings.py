"""Tests for typed, environment-backed application settings."""

from collections.abc import Iterator

import pytest

from packages.config import (
    AppEnvironment,
    ConfigurationError,
    LogLevel,
    load_persistence_settings,
    load_settings,
)

pytestmark = pytest.mark.unit

MODEL_ENVIRONMENT_VARIABLES = (
    "OLLAMA_BASE_URL",
    "OLLAMA_TEXT_MODEL",
    "OLLAMA_VISION_MODEL",
    "OLLAMA_EMBEDDING_MODEL",
    "OLLAMA_CONTEXT_LIMIT",
    "OLLAMA_REQUEST_TIMEOUT_SECONDS",
    "OLLAMA_MAX_RETRIES",
)


@pytest.fixture
def empty_model_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Remove model settings so tests never inherit a developer environment."""

    for variable in MODEL_ENVIRONMENT_VARIABLES:
        monkeypatch.delenv(variable, raising=False)
    yield


def test_missing_required_configuration_has_clear_error(
    empty_model_environment: None,
) -> None:
    """TC-2.1: every missing model setting is named in the startup error."""

    with pytest.raises(ConfigurationError) as captured:
        load_settings(env_file=None)

    message = str(captured.value)
    assert message.startswith("Invalid application configuration:")
    for variable in MODEL_ENVIRONMENT_VARIABLES:
        assert variable in message


def test_valid_environment_loads_typed_settings(
    monkeypatch: pytest.MonkeyPatch,
    empty_model_environment: None,
) -> None:
    """TC-2.2: valid environment values populate the typed settings model."""

    values = {
        "APP_ENV": "test",
        "LOG_LEVEL": "DEBUG",
        "DATABASE_URL": "postgresql+psycopg://app@127.0.0.1:5432/app_test",
        "DATABASE_POOL_SIZE": "7",
        "DATABASE_POOL_TIMEOUT_SECONDS": "12.5",
        "DATABASE_ECHO": "true",
        "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
        "OLLAMA_TEXT_MODEL": "qwen3:8b",
        "OLLAMA_VISION_MODEL": "moondream:latest",
        "OLLAMA_EMBEDDING_MODEL": "nomic-embed-text:v1.5",
        "OLLAMA_CONTEXT_LIMIT": "8192",
        "OLLAMA_REQUEST_TIMEOUT_SECONDS": "45.5",
        "OLLAMA_MAX_RETRIES": "3",
    }
    for variable, value in values.items():
        monkeypatch.setenv(variable, value)

    settings = load_settings(env_file=None)

    assert settings.app_env is AppEnvironment.TEST
    assert settings.log_level is LogLevel.DEBUG
    assert str(settings.database_url) == ("postgresql+psycopg://app@127.0.0.1:5432/app_test")
    assert settings.database_pool_size == 7
    assert settings.database_pool_timeout_seconds == 12.5
    assert settings.database_echo is True
    assert str(settings.ollama_base_url) == "http://127.0.0.1:11434/"
    assert settings.ollama_text_model == "qwen3:8b"
    assert settings.ollama_vision_model == "moondream:latest"
    assert settings.ollama_embedding_model == "nomic-embed-text:v1.5"
    assert settings.ollama_context_limit == 8192
    assert settings.ollama_request_timeout_seconds == 45.5
    assert settings.ollama_max_retries == 3


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("DATABASE_POOL_SIZE", "0"),
        ("DATABASE_POOL_TIMEOUT_SECONDS", "0"),
        ("OLLAMA_CONTEXT_LIMIT", "0"),
        ("OLLAMA_REQUEST_TIMEOUT_SECONDS", "0"),
        ("OLLAMA_MAX_RETRIES", "11"),
    ],
)
def test_invalid_numeric_limits_fail_configuration(
    monkeypatch: pytest.MonkeyPatch,
    empty_model_environment: None,
    variable: str,
    value: str,
) -> None:
    """Unsafe context, timeout, and retry limits are rejected."""

    valid_values = {
        "DATABASE_URL": "postgresql+psycopg://app@127.0.0.1:5432/app_test",
        "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
        "OLLAMA_TEXT_MODEL": "qwen3:8b",
        "OLLAMA_VISION_MODEL": "moondream:latest",
        "OLLAMA_EMBEDDING_MODEL": "nomic-embed-text:v1.5",
        "OLLAMA_CONTEXT_LIMIT": "8192",
        "OLLAMA_REQUEST_TIMEOUT_SECONDS": "45",
        "OLLAMA_MAX_RETRIES": "3",
    }
    valid_values[variable] = value
    for name, configured_value in valid_values.items():
        monkeypatch.setenv(name, configured_value)

    with pytest.raises(ConfigurationError, match=variable):
        load_settings(env_file=None)


@pytest.mark.parametrize(
    "database_url",
    [
        "sqlite:///local.db",
        "postgresql://app@127.0.0.1:5432/app_test",
        "postgresql+asyncpg://app@127.0.0.1:5432/app_test",
    ],
)
def test_non_psycopg_database_url_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
    empty_model_environment: None,
    database_url: str,
) -> None:
    """The persistence boundary cannot silently select another database driver."""

    valid_values = {
        "DATABASE_URL": database_url,
        "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
        "OLLAMA_TEXT_MODEL": "qwen3:8b",
        "OLLAMA_VISION_MODEL": "moondream:latest",
        "OLLAMA_EMBEDDING_MODEL": "nomic-embed-text:v1.5",
        "OLLAMA_CONTEXT_LIMIT": "8192",
        "OLLAMA_REQUEST_TIMEOUT_SECONDS": "45",
        "OLLAMA_MAX_RETRIES": "3",
    }
    for name, configured_value in valid_values.items():
        monkeypatch.setenv(name, configured_value)

    with pytest.raises(ConfigurationError, match="DATABASE_URL"):
        load_settings(env_file=None)


def test_persistence_settings_do_not_require_model_configuration(
    monkeypatch: pytest.MonkeyPatch,
    empty_model_environment: None,
) -> None:
    """Alembic can validate its connection settings without loading Ollama settings."""

    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://migration@127.0.0.1:5432/migration_test",
    )

    settings = load_persistence_settings(env_file=None)

    assert str(settings.database_url).endswith("/migration_test")
