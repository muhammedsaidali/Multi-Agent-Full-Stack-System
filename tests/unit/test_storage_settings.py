"""Tests for independently loadable object-storage configuration."""

import pytest

from packages.config import ConfigurationError, load_object_storage_settings

STORAGE_VARIABLES = (
    "STORAGE_ENDPOINT",
    "STORAGE_ACCESS_KEY",
    "STORAGE_SECRET_KEY",
    "STORAGE_BUCKET",
    "STORAGE_SIGNED_URL_EXPIRY_SECONDS",
    "UPLOAD_MAX_BYTES",
)


def clear_storage_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in STORAGE_VARIABLES:
        monkeypatch.delenv(variable, raising=False)


def test_missing_credentials_are_named_without_loading_other_services(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_storage_environment(monkeypatch)

    with pytest.raises(ConfigurationError) as captured:
        load_object_storage_settings(env_file=None)

    assert "STORAGE_ACCESS_KEY" in str(captured.value)
    assert "STORAGE_SECRET_KEY" in str(captured.value)


def test_valid_storage_settings_are_typed_and_secret_is_masked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_storage_environment(monkeypatch)
    values = {
        "STORAGE_ENDPOINT": "http://minio:9000",
        "STORAGE_ACCESS_KEY": "integration-user",
        "STORAGE_SECRET_KEY": "integration-secret",
        "STORAGE_BUCKET": "workspace-files",
        "STORAGE_SIGNED_URL_EXPIRY_SECONDS": "120",
        "UPLOAD_MAX_BYTES": "4096",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)

    settings = load_object_storage_settings(env_file=None)

    assert str(settings.storage_endpoint) == "http://minio:9000/"
    assert settings.storage_bucket == "workspace-files"
    assert settings.storage_signed_url_expiry_seconds == 120
    assert settings.upload_max_bytes == 4096
    assert settings.storage_secret_key.get_secret_value() == "integration-secret"
    assert "integration-secret" not in repr(settings)


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("STORAGE_BUCKET", "Unsafe_Bucket"),
        ("STORAGE_SIGNED_URL_EXPIRY_SECONDS", "0"),
        ("UPLOAD_MAX_BYTES", "0"),
    ],
)
def test_invalid_storage_limits_and_bucket_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    value: str,
) -> None:
    clear_storage_environment(monkeypatch)
    values = {
        "STORAGE_ACCESS_KEY": "integration-user",
        "STORAGE_SECRET_KEY": "integration-secret",
        variable: value,
    }
    for name, configured in values.items():
        monkeypatch.setenv(name, configured)

    with pytest.raises(ConfigurationError, match=variable):
        load_object_storage_settings(env_file=None)
