"""Tests for independently loadable Phase 07 visual-processing settings."""

import pytest

from packages.config import ConfigurationError, load_multimodal_processing_settings

MULTIMODAL_VARIABLES = (
    "MULTIMODAL_PROCESSING_ENABLED",
    "MULTIMODAL_PROCESSOR_VERSION",
    "MULTIMODAL_THUMBNAIL_MAX_PIXELS",
    "MULTIMODAL_IMAGE_MAX_PIXELS",
    "MULTIMODAL_BLUR_VARIANCE_THRESHOLD",
    "MULTIMODAL_LOW_CONFIDENCE_THRESHOLD",
    "MULTIMODAL_OCR_LANGUAGES",
    "MULTIMODAL_OCR_TIMEOUT_SECONDS",
)


def _clear_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in MULTIMODAL_VARIABLES:
        monkeypatch.delenv(variable, raising=False)


def test_default_multimodal_settings_are_versioned_and_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_environment(monkeypatch)

    settings = load_multimodal_processing_settings(env_file=None)

    assert settings.multimodal_processor_version == "multimodal-v1"
    assert settings.multimodal_processing_enabled is False
    assert settings.multimodal_thumbnail_max_pixels == 512
    assert settings.multimodal_image_max_pixels == 40_000_000
    assert settings.multimodal_blur_variance_threshold == 18
    assert settings.multimodal_low_confidence_threshold == 0.55
    assert settings.multimodal_ocr_languages == "eng"
    assert settings.multimodal_ocr_timeout_seconds == 120


def test_multimodal_settings_load_without_service_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_environment(monkeypatch)
    monkeypatch.delenv("STORAGE_ACCESS_KEY", raising=False)
    monkeypatch.delenv("OLLAMA_TEXT_MODEL", raising=False)
    monkeypatch.setenv("MULTIMODAL_OCR_LANGUAGES", "eng+ara")

    settings = load_multimodal_processing_settings(env_file=None)

    assert settings.multimodal_ocr_languages == "eng+ara"


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("MULTIMODAL_PROCESSOR_VERSION", "   "),
        ("MULTIMODAL_THUMBNAIL_MAX_PIXELS", "63"),
        ("MULTIMODAL_IMAGE_MAX_PIXELS", "0"),
        ("MULTIMODAL_BLUR_VARIANCE_THRESHOLD", "0"),
        ("MULTIMODAL_LOW_CONFIDENCE_THRESHOLD", "1.1"),
        ("MULTIMODAL_OCR_LANGUAGES", "eng;unsafe"),
        ("MULTIMODAL_OCR_TIMEOUT_SECONDS", "0"),
    ],
)
def test_invalid_multimodal_settings_name_the_variable(
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    value: str,
) -> None:
    _clear_environment(monkeypatch)
    monkeypatch.setenv(variable, value)

    with pytest.raises(ConfigurationError, match=variable):
        load_multimodal_processing_settings(env_file=None)
