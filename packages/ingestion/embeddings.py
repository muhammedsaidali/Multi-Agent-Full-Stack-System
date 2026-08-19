"""Direct-image and semantic-text embedding boundaries for visual evidence."""

from __future__ import annotations

import io
import math
from typing import Protocol

from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError

from packages.ingestion.errors import EmbeddingProviderError
from packages.models import ModelGateway, ModelGatewayError


class ImageEmbedder(Protocol):
    """Create a vector directly from retained image bytes."""

    @property
    def model_version(self) -> str: ...

    def embed(self, image: bytes) -> list[float]: ...


class TextEmbedder(Protocol):
    """Create a semantic vector from searchable visual text."""

    @property
    def model_version(self) -> str: ...

    def embed(self, text: str) -> list[float]: ...


class PerceptualImageEmbedder:
    """Build a normalized 64-value color-and-edge descriptor from pixels."""

    @property
    def model_version(self) -> str:
        return "perceptual-rgb-edge-v1"

    def embed(self, image: bytes) -> list[float]:
        if not image:
            raise EmbeddingProviderError("image embedding input must not be empty")
        try:
            with Image.open(io.BytesIO(image)) as source:
                prepared = ImageOps.exif_transpose(source).convert("RGB")
                prepared.thumbnail((64, 64), Image.Resampling.LANCZOS)
                prepared.load()
        except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError) as error:
            raise EmbeddingProviderError("image embedding input is invalid") from error

        pixels = max(1, prepared.width * prepared.height)
        color_histogram = prepared.histogram()
        vector: list[float] = []
        for channel in range(3):
            offset = channel * 256
            for bucket in range(16):
                start = offset + bucket * 16
                vector.append(sum(color_histogram[start : start + 16]) / pixels)

        edges = ImageOps.grayscale(prepared).filter(ImageFilter.FIND_EDGES)
        edge_histogram = edges.histogram()
        for bucket in range(16):
            start = bucket * 16
            vector.append(sum(edge_histogram[start : start + 16]) / pixels)
        return _validate_vector(vector, operation="image embedding")


class GatewayTextEmbedder:
    """Generate visual search text vectors through the configured model gateway."""

    def __init__(self, gateway: ModelGateway, *, model_version: str) -> None:
        if not model_version.strip():
            raise ValueError("model_version must not be blank")
        self._gateway = gateway
        self._model_version = model_version.strip()

    @property
    def model_version(self) -> str:
        return self._model_version

    def embed(self, text: str) -> list[float]:
        normalized = text.strip()
        if not normalized:
            raise EmbeddingProviderError("text embedding input must not be empty")
        try:
            vector = self._gateway.generate_embedding(normalized)
        except ModelGatewayError as error:
            raise EmbeddingProviderError("text embedding provider failed") from error
        return _validate_vector(vector, operation="text embedding")


def _validate_vector(vector: list[float], *, operation: str) -> list[float]:
    if not vector or not all(math.isfinite(value) for value in vector):
        raise EmbeddingProviderError(f"{operation} returned an invalid vector")
    magnitude = math.sqrt(sum(value * value for value in vector))
    if magnitude == 0:
        raise EmbeddingProviderError(f"{operation} returned a zero vector")
    return [value / magnitude for value in vector]
