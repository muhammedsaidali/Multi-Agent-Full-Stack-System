"""Provider-neutral dense query embedding boundary."""

from collections.abc import Sequence
from typing import Protocol


class DenseQueryEncoder(Protocol):
    """Create one semantic query vector through an injectable model boundary."""

    @property
    def model_version(self) -> str:
        """Return the embedding version recorded in diagnostics."""

        ...

    def embed(self, text: str) -> Sequence[float]:
        """Embed one normalized non-empty query."""

        ...
