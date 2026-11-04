"""Safe, confidence-aware processing for retained visual evidence."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageFilter, ImageOps, ImageStat, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field

from packages.config import MultimodalProcessingSettings
from packages.domain import VisualAssetType, VisualProcessingStatus
from packages.ingestion.errors import InvalidImageError, VisionProviderError
from packages.ingestion.parsers import OcrEngine, normalize_text
from packages.models import ModelGateway, ModelGatewayError, ModelResponseError, ModelTimeoutError

SUPPORTED_MEDIA_TYPES = {"image/png": "PNG", "image/jpeg": "JPEG"}
OCR_VISUAL_TYPES = frozenset(
    {
        VisualAssetType.SCREENSHOT,
        VisualAssetType.CHART,
        VisualAssetType.TABLE,
        VisualAssetType.DIAGRAM,
        VisualAssetType.PDF_IMAGE,
    }
)


class VisionAnalysis(BaseModel):
    """Schema-bound visual evidence returned by the vision model."""

    model_config = ConfigDict(extra="forbid")

    description: str | None = None
    readability: str = Field(pattern=r"^(readable|partial|unreadable)$")
    confidence: float = Field(ge=0, le=1)
    title: str | None = None
    labels: list[str] = Field(default_factory=list)
    major_trends: list[str] = Field(default_factory=list)
    table_markdown: str | None = None


@dataclass(frozen=True, slots=True)
class PreparedVisual:
    """Validated image bytes and confidence-aware semantic enrichment."""

    visual_type: VisualAssetType
    original_bytes: bytes
    thumbnail_bytes: bytes
    sha256: str
    thumbnail_sha256: str
    media_type: str
    width_pixels: int
    height_pixels: int
    ocr_text: str
    vision_description: str | None
    structured_output: dict[str, object]
    confidence: float
    status: VisualProcessingStatus
    processor_version: str
    failure_reason: str | None = None


class MultimodalImageProcessor:
    """Validate, thumbnail, OCR, and describe one image without persistence."""

    def __init__(
        self,
        gateway: ModelGateway,
        ocr_engine: OcrEngine,
        settings: MultimodalProcessingSettings,
    ) -> None:
        self._gateway = gateway
        self._ocr_engine = ocr_engine
        self._settings = settings

    @property
    def processor_version(self) -> str:
        """Return the configured version persisted with every processing outcome."""

        return self._settings.multimodal_processor_version

    def process(
        self,
        data: bytes,
        *,
        media_type: str,
        visual_type: VisualAssetType,
    ) -> PreparedVisual:
        """Return safe visual enrichment while retaining the exact original bytes."""

        original = bytes(data)
        image = self._decode(original, media_type=media_type)
        thumbnail = self._thumbnail(image)
        ocr_text = self._extract_ocr(image, visual_type=visual_type)
        quality = self._quality_score(image)
        common = {
            "visual_type": visual_type,
            "original_bytes": original,
            "thumbnail_bytes": thumbnail,
            "sha256": hashlib.sha256(original).hexdigest(),
            "thumbnail_sha256": hashlib.sha256(thumbnail).hexdigest(),
            "media_type": media_type,
            "width_pixels": image.width,
            "height_pixels": image.height,
            "ocr_text": ocr_text,
            "processor_version": self._settings.multimodal_processor_version,
        }
        if quality < self._settings.multimodal_low_confidence_threshold:
            return PreparedVisual(
                **common,
                vision_description=None,
                structured_output={"quality_reason": "blurred_or_low_detail"},
                confidence=quality,
                status=VisualProcessingStatus.LOW_CONFIDENCE,
                failure_reason="image quality is below the configured confidence threshold",
            )

        try:
            analysis = self._gateway.analyze_image_structured(
                _prompt_for(visual_type),
                original,
                VisionAnalysis,
                media_type=media_type,
            )
        except (ModelResponseError, ModelTimeoutError) as error:
            if visual_type is not VisualAssetType.PDF_IMAGE:
                raise VisionProviderError("vision provider failed") from error
            timed_out = isinstance(error, ModelTimeoutError)
            return PreparedVisual(
                **common,
                vision_description=None,
                structured_output={
                    "quality_reason": "vision_timeout" if timed_out else "invalid_vision_output"
                },
                confidence=0.0,
                status=VisualProcessingStatus.UNREADABLE,
                failure_reason=(
                    "vision provider timed out"
                    if timed_out
                    else "vision provider returned invalid structured output"
                ),
            )
        except ModelGatewayError as error:
            raise VisionProviderError("vision provider failed") from error

        description = _clean_optional(analysis.description)
        if visual_type is VisualAssetType.PHOTOGRAPH and description is None:
            try:
                description = _clean_optional(
                    self._gateway.analyze_image(
                        "Describe this image.", original, media_type=media_type
                    )
                )
            except ModelGatewayError:
                description = None
            if description is None:
                return PreparedVisual(
                    **common,
                    vision_description=None,
                    structured_output={"quality_reason": "empty_vision_description"},
                    confidence=0.0,
                    status=VisualProcessingStatus.UNREADABLE,
                    failure_reason="vision model returned no usable description",
                )
            return PreparedVisual(
                **common,
                vision_description=description,
                structured_output={
                    **analysis.model_dump(mode="json"),
                    "description_source": "unstructured_fallback",
                },
                confidence=min(quality, analysis.confidence),
                status=VisualProcessingStatus.LOW_CONFIDENCE,
                failure_reason="structured vision description was empty",
            )

        confidence = min(quality, analysis.confidence)
        status = _status_for(analysis, confidence, self._settings)
        failure_reason = None
        if status is VisualProcessingStatus.UNREADABLE:
            failure_reason = "vision model marked the image unreadable"
        elif status is VisualProcessingStatus.LOW_CONFIDENCE:
            failure_reason = "visual analysis confidence is below the configured threshold"
        return PreparedVisual(
            **common,
            vision_description=description,
            structured_output=analysis.model_dump(mode="json"),
            confidence=confidence,
            status=status,
            failure_reason=failure_reason,
        )

    def _decode(self, data: bytes, *, media_type: str) -> Image.Image:
        expected_format = SUPPORTED_MEDIA_TYPES.get(media_type)
        if expected_format is None:
            raise InvalidImageError("image MIME type is unsupported")
        if not data:
            raise InvalidImageError("image data must not be empty")
        try:
            with Image.open(io.BytesIO(data)) as probe:
                if probe.format != expected_format:
                    raise InvalidImageError("image bytes do not match the declared MIME type")
                width, height = probe.size
                if width <= 0 or height <= 0:
                    raise InvalidImageError("image dimensions are invalid")
                if width * height > self._settings.multimodal_image_max_pixels:
                    raise InvalidImageError("image exceeds the configured pixel limit")
                probe.verify()
            with Image.open(io.BytesIO(data)) as source:
                image = ImageOps.exif_transpose(source).convert("RGB")
                image.load()
                return image
        except InvalidImageError:
            raise
        except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError) as error:
            raise InvalidImageError("image data is corrupted or unsupported") from error

    def _thumbnail(self, image: Image.Image) -> bytes:
        thumbnail = image.copy()
        limit = self._settings.multimodal_thumbnail_max_pixels
        thumbnail.thumbnail((limit, limit), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        thumbnail.save(output, format="PNG", compress_level=9)
        return output.getvalue()

    def _extract_ocr(self, image: Image.Image, *, visual_type: VisualAssetType) -> str:
        if visual_type not in OCR_VISUAL_TYPES:
            return ""
        output = io.BytesIO()
        image.save(output, format="PNG")
        text = self._ocr_engine.extract_text(
            output.getvalue(),
            languages=self._settings.multimodal_ocr_languages,
        )
        return "\n".join(line.strip() for line in normalize_text(text).splitlines()).strip()

    def _quality_score(self, image: Image.Image) -> float:
        grayscale = ImageOps.grayscale(image)
        if grayscale.width > 2 and grayscale.height > 2:
            grayscale = grayscale.crop((1, 1, grayscale.width - 1, grayscale.height - 1))
        edge_variance = float(ImageStat.Stat(grayscale.filter(ImageFilter.FIND_EDGES)).var[0])
        return min(1.0, edge_variance / self._settings.multimodal_blur_variance_threshold)


def _status_for(
    analysis: VisionAnalysis,
    confidence: float,
    settings: MultimodalProcessingSettings,
) -> VisualProcessingStatus:
    if analysis.readability == "unreadable":
        return VisualProcessingStatus.UNREADABLE
    if confidence < settings.multimodal_low_confidence_threshold:
        return VisualProcessingStatus.LOW_CONFIDENCE
    return VisualProcessingStatus.READY


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _prompt_for(visual_type: VisualAssetType) -> str:
    instructions = {
        VisualAssetType.PHOTOGRAPH: (
            "Describe only visible subjects, setting, actions, colors, and spatial relationships. "
            "Do not infer identity or hidden context."
        ),
        VisualAssetType.SCREENSHOT: (
            "Describe the interface layout and visible controls. Summarize visible text without "
            "inventing clipped content."
        ),
        VisualAssetType.CHART: (
            "Capture the visible title, axis or legend labels, and major trends. Include numeric "
            "values only when legible."
        ),
        VisualAssetType.TABLE: (
            "Represent legible cells in table_markdown. Mark readability unreadable when the table "
            "cannot be transcribed reliably."
        ),
        VisualAssetType.DIAGRAM: (
            "Describe visible nodes, labels, arrows, and relationships without adding unstated links."
        ),
        VisualAssetType.PDF_IMAGE: (
            "Describe this retained PDF-page visual as source evidence, including visible text, "
            "layout, and relationships."
        ),
    }
    return (
        "Return the requested JSON schema. Use readability readable, partial, or unreadable and a "
        "0-to-1 confidence. If evidence is unclear, lower confidence and omit uncertain details. "
        + instructions[visual_type]
    )
