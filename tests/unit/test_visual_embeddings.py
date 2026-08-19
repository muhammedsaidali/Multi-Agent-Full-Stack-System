"""Phase 07 direct-image and semantic-text embedding tests."""

from __future__ import annotations

import io
import math

import pytest
from PIL import Image

from packages.ingestion import (
    EmbeddingProviderError,
    GatewayTextEmbedder,
    PerceptualImageEmbedder,
)


def _png(color: str) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (32, 32), color).save(output, format="PNG")
    return output.getvalue()


def test_perceptual_image_embedding_is_normalized_and_pixel_derived() -> None:
    embedder = PerceptualImageEmbedder()

    red = embedder.embed(_png("red"))
    blue = embedder.embed(_png("blue"))

    assert embedder.model_version == "perceptual-rgb-edge-v1"
    assert len(red) == len(blue) == 64
    assert math.sqrt(sum(value * value for value in red)) == pytest.approx(1)
    assert red != blue


def test_perceptual_image_embedding_rejects_invalid_bytes() -> None:
    with pytest.raises(EmbeddingProviderError, match="invalid"):
        PerceptualImageEmbedder().embed(b"not-an-image")


class RecordingGateway:
    def __init__(self, vector: list[float]) -> None:
        self.vector = vector
        self.calls: list[str] = []

    def generate_embedding(self, text: str) -> list[float]:
        self.calls.append(text)
        return self.vector


def test_gateway_text_embedding_is_versioned_normalized_and_validated() -> None:
    gateway = RecordingGateway([3.0, 4.0])
    embedder = GatewayTextEmbedder(gateway, model_version="nomic-v1")

    vector = embedder.embed("  searchable visual evidence  ")

    assert embedder.model_version == "nomic-v1"
    assert gateway.calls == ["searchable visual evidence"]
    assert vector == pytest.approx([0.6, 0.8])


@pytest.mark.parametrize("vector", [[], [0.0, 0.0], [float("nan")]])
def test_gateway_text_embedding_rejects_invalid_vectors(vector: list[float]) -> None:
    with pytest.raises(EmbeddingProviderError, match=r"invalid|zero"):
        GatewayTextEmbedder(RecordingGateway(vector), model_version="test").embed("evidence")
