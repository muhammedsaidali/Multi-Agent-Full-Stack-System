"""Tests for deterministic Unicode sparse lexical encoding."""

import math

import pytest

from packages.retrieval import HashedTermFrequencyEncoder, SparseEncodingError


def test_exact_keyword_uses_same_sparse_dimension() -> None:
    encoder = HashedTermFrequencyEncoder()

    document = encoder.embed("Quarterly account ZXQ-491 threshold")
    query = encoder.embed("ZXQ-491")

    assert set(document.indices) & set(query.indices)
    assert math.sqrt(sum(value * value for value in document.values)) == pytest.approx(1.0)
    assert math.sqrt(sum(value * value for value in query.values)) == pytest.approx(1.0)


def test_sparse_encoding_is_casefolded_unicode_and_repeatable() -> None:
    encoder = HashedTermFrequencyEncoder(bucket_count=4096)

    first = encoder.embed("CAFÉ مرحبا café")
    second = encoder.embed("café مرحبا CAFÉ")

    assert first == second
    assert first.indices == tuple(sorted(first.indices))
    assert encoder.model_version == "hashed-tf-blake2b-v1:4096"


def test_repeated_terms_receive_higher_log_frequency_weight() -> None:
    encoder = HashedTermFrequencyEncoder()
    vector = encoder.embed("alpha alpha alpha beta")
    alpha = encoder.embed("alpha").indices[0]
    beta = encoder.embed("beta").indices[0]
    weights = dict(zip(vector.indices, vector.values, strict=True))

    assert weights[alpha] > weights[beta]


@pytest.mark.parametrize("text", ["", "   ", "___", "!!!"])
def test_sparse_encoding_rejects_text_without_searchable_terms(text: str) -> None:
    with pytest.raises(SparseEncodingError, match="searchable term"):
        HashedTermFrequencyEncoder().embed(text)


def test_sparse_encoder_rejects_unsafe_small_hash_space() -> None:
    with pytest.raises(SparseEncodingError, match="at least 1024"):
        HashedTermFrequencyEncoder(bucket_count=1023)
