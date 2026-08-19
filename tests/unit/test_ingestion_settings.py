"""Tests for independently loadable asynchronous-ingestion configuration."""

import pytest

from packages.config import ConfigurationError, load_ingestion_settings

INGESTION_VARIABLES = (
    "REDIS_URL",
    "INGESTION_QUEUE_NAME",
    "INGESTION_MAX_RETRIES",
    "INGESTION_RETRY_BACKOFF_SECONDS",
    "INGESTION_VISIBILITY_TIMEOUT_SECONDS",
    "INGESTION_WORKER_HEALTH_TIMEOUT_SECONDS",
)


def clear_ingestion_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in INGESTION_VARIABLES:
        monkeypatch.delenv(variable, raising=False)


def test_default_ingestion_settings_are_local_and_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_ingestion_environment(monkeypatch)

    settings = load_ingestion_settings(env_file=None)

    assert str(settings.redis_url) == "redis://127.0.0.1:6379/0"
    assert settings.ingestion_queue_name == "ingestion"
    assert settings.ingestion_max_retries == 3
    assert settings.ingestion_retry_backoff_seconds == 2.0
    assert settings.ingestion_visibility_timeout_seconds == 3600


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("REDIS_URL", "http://redis:6379"),
        ("INGESTION_QUEUE_NAME", "unsafe queue"),
        ("INGESTION_MAX_RETRIES", "-1"),
        ("INGESTION_RETRY_BACKOFF_SECONDS", "0"),
        ("INGESTION_VISIBILITY_TIMEOUT_SECONDS", "0"),
        ("INGESTION_WORKER_HEALTH_TIMEOUT_SECONDS", "0"),
    ],
)
def test_invalid_ingestion_settings_are_named(
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    value: str,
) -> None:
    clear_ingestion_environment(monkeypatch)
    monkeypatch.setenv(variable, value)

    with pytest.raises(ConfigurationError, match=variable):
        load_ingestion_settings(env_file=None)
