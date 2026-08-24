"""Tests for independently loadable Phase 08 retrieval settings."""

import pytest

from packages.config import ConfigurationError, load_retrieval_settings

RETRIEVAL_VARIABLES = (
    "QDRANT_URL",
    "QDRANT_API_KEY",
    "QDRANT_COLLECTION_NAME",
    "QDRANT_TEXT_DENSE_VECTOR_NAME",
    "QDRANT_IMAGE_DENSE_VECTOR_NAME",
    "QDRANT_SPARSE_VECTOR_NAME",
    "QDRANT_TEXT_DENSE_VECTOR_SIZE",
    "QDRANT_IMAGE_DENSE_VECTOR_SIZE",
    "QDRANT_REQUEST_TIMEOUT_SECONDS",
    "RETRIEVAL_CANDIDATE_POOL_SIZE",
    "RETRIEVAL_FUSED_CANDIDATE_LIMIT",
    "RETRIEVAL_RRF_RANK_CONSTANT",
    "RETRIEVAL_SPARSE_HASH_BUCKETS",
    "RETRIEVAL_CONTEXT_BUDGET",
    "RETRIEVAL_MIN_RELEVANCE_SCORE",
    "RETRIEVAL_INDEXING_ENABLED",
)


def _clear_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in RETRIEVAL_VARIABLES:
        monkeypatch.delenv(variable, raising=False)


def test_default_retrieval_settings_define_named_vector_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_environment(monkeypatch)

    settings = load_retrieval_settings(env_file=None)

    assert str(settings.qdrant_url) == "http://127.0.0.1:6333/"
    assert settings.qdrant_api_key is None
    assert settings.qdrant_collection_name == "multi_agent_evidence"
    assert settings.qdrant_text_dense_vector_name == "text_dense"
    assert settings.qdrant_image_dense_vector_name == "image_dense"
    assert settings.qdrant_sparse_vector_name == "text_sparse"
    assert settings.qdrant_text_dense_vector_size == 768
    assert settings.qdrant_image_dense_vector_size == 64
    assert settings.retrieval_candidate_pool_size == 20
    assert settings.retrieval_fused_candidate_limit == 20
    assert settings.retrieval_rrf_rank_constant == 60
    assert settings.retrieval_sparse_hash_buckets == 1_048_576
    assert settings.retrieval_context_budget == 6000
    assert settings.retrieval_min_relevance_score == 0.2
    assert settings.retrieval_indexing_enabled is False


def test_retrieval_settings_load_without_unrelated_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_environment(monkeypatch)
    monkeypatch.delenv("STORAGE_ACCESS_KEY", raising=False)
    monkeypatch.delenv("OLLAMA_TEXT_MODEL", raising=False)
    monkeypatch.setenv("QDRANT_COLLECTION_NAME", "workspace_evidence_v2")
    monkeypatch.setenv("RETRIEVAL_INDEXING_ENABLED", "true")

    settings = load_retrieval_settings(env_file=None)

    assert settings.qdrant_collection_name == "workspace_evidence_v2"
    assert settings.retrieval_indexing_enabled is True


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("QDRANT_COLLECTION_NAME", "bad name"),
        ("QDRANT_TEXT_DENSE_VECTOR_SIZE", "0"),
        ("QDRANT_IMAGE_DENSE_VECTOR_SIZE", "0"),
        ("QDRANT_REQUEST_TIMEOUT_SECONDS", "0"),
        ("RETRIEVAL_CANDIDATE_POOL_SIZE", "4"),
        ("RETRIEVAL_FUSED_CANDIDATE_LIMIT", "0"),
        ("RETRIEVAL_RRF_RANK_CONSTANT", "0"),
        ("RETRIEVAL_SPARSE_HASH_BUCKETS", "1023"),
        ("RETRIEVAL_CONTEXT_BUDGET", "0"),
        ("RETRIEVAL_MIN_RELEVANCE_SCORE", "1.1"),
    ],
)
def test_invalid_retrieval_settings_name_the_variable(
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    value: str,
) -> None:
    _clear_environment(monkeypatch)
    monkeypatch.setenv(variable, value)

    with pytest.raises(ConfigurationError, match=variable):
        load_retrieval_settings(env_file=None)


def test_retrieval_vector_names_must_be_distinct(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_environment(monkeypatch)
    monkeypatch.setenv("QDRANT_SPARSE_VECTOR_NAME", "text_dense")

    with pytest.raises(ConfigurationError, match="Qdrant vector names must be distinct"):
        load_retrieval_settings(env_file=None)
