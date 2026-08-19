"""Tests for independently loadable Phase 06 document-processing settings."""

import pytest

from packages.config import ConfigurationError, load_document_processing_settings

PROCESSING_VARIABLES = (
    "DOCUMENT_PARSER_VERSION",
    "DOCUMENT_CHUNKER_VERSION",
    "DOCUMENT_OCR_MIN_TEXT_CHARACTERS",
    "DOCUMENT_OCR_LANGUAGES",
    "DOCUMENT_OCR_TIMEOUT_SECONDS",
    "DOCUMENT_PDF_RENDER_DPI",
    "DOCUMENT_PARENT_CHUNK_MAX_CHARACTERS",
    "DOCUMENT_CHILD_CHUNK_MAX_CHARACTERS",
    "DOCUMENT_CHILD_CHUNK_OVERLAP_CHARACTERS",
)


def clear_processing_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in PROCESSING_VARIABLES:
        monkeypatch.delenv(variable, raising=False)


def test_default_processing_settings_are_versioned_and_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_processing_environment(monkeypatch)

    settings = load_document_processing_settings(env_file=None)

    assert settings.document_parser_version == "pdf-v1"
    assert settings.document_chunker_version == "parent-child-v1"
    assert settings.document_ocr_min_text_characters == 40
    assert settings.document_ocr_languages == "eng"
    assert settings.document_ocr_timeout_seconds == 120
    assert settings.document_pdf_render_dpi == 150
    assert settings.document_parent_chunk_max_characters == 2000
    assert settings.document_child_chunk_max_characters == 800
    assert settings.document_child_chunk_overlap_characters == 100


def test_processing_settings_load_without_service_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_processing_environment(monkeypatch)
    monkeypatch.delenv("STORAGE_ACCESS_KEY", raising=False)
    monkeypatch.delenv("STORAGE_SECRET_KEY", raising=False)
    monkeypatch.delenv("OLLAMA_TEXT_MODEL", raising=False)
    monkeypatch.setenv("DOCUMENT_OCR_LANGUAGES", "eng+ara")
    monkeypatch.setenv("DOCUMENT_CHILD_CHUNK_OVERLAP_CHARACTERS", "0")

    settings = load_document_processing_settings(env_file=None)

    assert settings.document_ocr_languages == "eng+ara"
    assert settings.document_child_chunk_overlap_characters == 0


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("DOCUMENT_PARSER_VERSION", "   "),
        ("DOCUMENT_CHUNKER_VERSION", "   "),
        ("DOCUMENT_OCR_MIN_TEXT_CHARACTERS", "0"),
        ("DOCUMENT_OCR_LANGUAGES", "eng;rm -rf"),
        ("DOCUMENT_OCR_TIMEOUT_SECONDS", "0"),
        ("DOCUMENT_PDF_RENDER_DPI", "601"),
        ("DOCUMENT_PARENT_CHUNK_MAX_CHARACTERS", "0"),
        ("DOCUMENT_CHILD_CHUNK_MAX_CHARACTERS", "0"),
        ("DOCUMENT_CHILD_CHUNK_OVERLAP_CHARACTERS", "-1"),
    ],
)
def test_invalid_individual_processing_settings_are_named(
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    value: str,
) -> None:
    clear_processing_environment(monkeypatch)
    monkeypatch.setenv(variable, value)

    with pytest.raises(ConfigurationError, match=variable):
        load_document_processing_settings(env_file=None)


def test_child_limit_cannot_exceed_parent_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_processing_environment(monkeypatch)
    monkeypatch.setenv("DOCUMENT_PARENT_CHUNK_MAX_CHARACTERS", "100")
    monkeypatch.setenv("DOCUMENT_CHILD_CHUNK_MAX_CHARACTERS", "101")

    with pytest.raises(ConfigurationError, match="DOCUMENT_CHILD_CHUNK_MAX_CHARACTERS"):
        load_document_processing_settings(env_file=None)


def test_overlap_must_be_smaller_than_child_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_processing_environment(monkeypatch)
    monkeypatch.setenv("DOCUMENT_CHILD_CHUNK_MAX_CHARACTERS", "100")
    monkeypatch.setenv("DOCUMENT_CHILD_CHUNK_OVERLAP_CHARACTERS", "100")

    with pytest.raises(ConfigurationError, match="DOCUMENT_CHILD_CHUNK_OVERLAP_CHARACTERS"):
        load_document_processing_settings(env_file=None)
