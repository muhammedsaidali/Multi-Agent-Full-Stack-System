"""Deterministic Unicode lexical hashing for Qdrant sparse vectors."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter

from packages.retrieval.contracts import SparseVectorValues

TOKEN_PATTERN = re.compile(r"[^\W_]+(?:['\u2019-][^\W_]+)*", re.UNICODE)


class SparseEncodingError(ValueError):
    """Text cannot produce a safe sparse representation."""


class HashedTermFrequencyEncoder:
    """Map normalized terms to stable weighted dimensions without a mutable vocabulary."""

    def __init__(self, *, bucket_count: int = 1_048_576) -> None:
        if bucket_count < 1024:
            raise SparseEncodingError("sparse hash bucket count must be at least 1024")
        self._bucket_count = bucket_count

    @property
    def model_version(self) -> str:
        """Identify the lexical representation in diagnostics and payloads."""

        return f"hashed-tf-blake2b-v1:{self._bucket_count}"

    def embed(self, text: str) -> SparseVectorValues:
        """Return sorted L2-normalized log-frequency sparse values."""

        terms = [match.group(0).casefold() for match in TOKEN_PATTERN.finditer(text)]
        if not terms:
            raise SparseEncodingError("sparse embedding text must contain a searchable term")
        dimensions: Counter[int] = Counter(self._dimension(term) for term in terms)
        weighted = {index: 1.0 + math.log(frequency) for index, frequency in dimensions.items()}
        magnitude = math.sqrt(sum(value * value for value in weighted.values()))
        ordered = sorted(weighted)
        return SparseVectorValues(
            indices=tuple(ordered),
            values=tuple(weighted[index] / magnitude for index in ordered),
        )

    def _dimension(self, term: str) -> int:
        digest = hashlib.blake2b(term.encode("utf-8"), digest_size=8).digest()
        return int.from_bytes(digest, byteorder="big", signed=False) % self._bucket_count
