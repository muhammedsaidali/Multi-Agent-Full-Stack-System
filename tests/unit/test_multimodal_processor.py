"""Phase 07 safe visual enrichment tests."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import TypeVar

import pytest
from PIL import Image, ImageDraw
from pydantic import BaseModel

from packages.config import MultimodalProcessingSettings
from packages.domain import VisualAssetType, VisualProcessingStatus
from packages.ingestion import InvalidImageError, MultimodalImageProcessor, VisionAnalysis
from packages.ingestion.errors import VisionProviderError
from packages.models import ModelResponseError, ModelTimeoutError

StructuredResultT = TypeVar("StructuredResultT", bound=BaseModel)


@dataclass
class RecordingGateway:
    analysis: VisionAnalysis
    calls: list[tuple[str, bytes, str]] = field(default_factory=list)

    def analyze_image_structured(
        self,
        prompt: str,
        image: bytes,
        schema: type[StructuredResultT],
        *,
        media_type: str = "image/png",
    ) -> StructuredResultT:
        self.calls.append((prompt, image, media_type))
        return schema.model_validate(self.analysis.model_dump())


@dataclass
class RecordingOcr:
    text: str = ""
    calls: list[tuple[bytes, str]] = field(default_factory=list)

    def extract_text(self, image_bytes: bytes, *, languages: str) -> str:
        self.calls.append((image_bytes, languages))
        return self.text


def _image_bytes(*, image_format: str = "PNG", detailed: bool = True) -> bytes:
    image = Image.new("RGB", (180, 120), "white")
    if detailed:
        draw = ImageDraw.Draw(image)
        draw.rectangle((10, 10, 170, 110), outline="black", width=4)
        draw.line((10, 60, 170, 30), fill="blue", width=5)
        draw.text((20, 75), "Revenue 2026", fill="black")
    output = io.BytesIO()
    image.save(output, format=image_format)
    return output.getvalue()


def _settings(**overrides: object) -> MultimodalProcessingSettings:
    values: dict[str, object] = {
        "multimodal_thumbnail_max_pixels": 64,
        "multimodal_blur_variance_threshold": 0.01,
        "multimodal_low_confidence_threshold": 0.5,
    }
    values.update(overrides)
    return MultimodalProcessingSettings.model_validate(values)


def _analysis(**overrides: object) -> VisionAnalysis:
    values: dict[str, object] = {
        "description": "A blue line rises across a labeled chart.",
        "readability": "readable",
        "confidence": 0.9,
        "title": "Revenue 2026",
        "labels": ["Revenue"],
        "major_trends": ["rising"],
        "table_markdown": None,
    }
    values.update(overrides)
    return VisionAnalysis.model_validate(values)


def test_photograph_is_described_and_exact_original_is_retained() -> None:
    original = _image_bytes()
    gateway = RecordingGateway(_analysis(description="A bordered scene with a blue line."))
    ocr = RecordingOcr()

    result = MultimodalImageProcessor(gateway, ocr, _settings()).process(
        original,
        media_type="image/png",
        visual_type=VisualAssetType.PHOTOGRAPH,
    )

    assert result.status is VisualProcessingStatus.READY
    assert result.original_bytes == original
    assert result.thumbnail_bytes.startswith(b"\x89PNG")
    with Image.open(io.BytesIO(result.thumbnail_bytes)) as thumbnail:
        assert max(thumbnail.size) <= 64
    assert result.vision_description == "A bordered scene with a blue line."
    assert ocr.calls == []
    assert gateway.calls[0][1] == original


def test_photograph_uses_low_confidence_plain_description_when_schema_is_empty() -> None:
    class EmptyStructuredGateway(RecordingGateway):
        def analyze_image(
            self, prompt: str, image: bytes, *, media_type: str = "image/png"
        ) -> str:
            assert prompt == "Describe this image."
            assert image.startswith(b"\x89PNG")
            assert media_type == "image/png"
            return "A red mug beside a blue notebook."

    gateway = EmptyStructuredGateway(_analysis(description=None))
    result = MultimodalImageProcessor(gateway, RecordingOcr(), _settings()).process(
        _image_bytes(), media_type="image/png", visual_type=VisualAssetType.PHOTOGRAPH
    )

    assert result.status is VisualProcessingStatus.LOW_CONFIDENCE
    assert result.vision_description == "A red mug beside a blue notebook."
    assert result.structured_output["description_source"] == "unstructured_fallback"


def test_photograph_with_no_usable_description_is_not_marked_ready() -> None:
    class EmptyVisionGateway(RecordingGateway):
        def analyze_image(
            self, prompt: str, image: bytes, *, media_type: str = "image/png"
        ) -> str:
            del prompt, image, media_type
            return "  "

    gateway = EmptyVisionGateway(_analysis(description=None))
    result = MultimodalImageProcessor(gateway, RecordingOcr(), _settings()).process(
        _image_bytes(), media_type="image/png", visual_type=VisualAssetType.PHOTOGRAPH
    )

    assert result.status is VisualProcessingStatus.UNREADABLE
    assert result.vision_description is None
    assert result.structured_output == {"quality_reason": "empty_vision_description"}


def test_screenshot_ocr_is_normalized_and_preserved_for_search() -> None:
    gateway = RecordingGateway(_analysis())
    ocr = RecordingOcr("  Account total\r\n  EUR 12  ")

    result = MultimodalImageProcessor(gateway, ocr, _settings()).process(
        _image_bytes(),
        media_type="image/png",
        visual_type=VisualAssetType.SCREENSHOT,
    )

    assert result.ocr_text == "Account total\nEUR 12"
    assert ocr.calls[0][0].startswith(b"\x89PNG")
    assert ocr.calls[0][1] == "eng"
    assert "interface layout" in gateway.calls[0][0]


def test_chart_retains_title_labels_and_major_trends_as_structured_output() -> None:
    gateway = RecordingGateway(_analysis())

    result = MultimodalImageProcessor(gateway, RecordingOcr("Revenue 2026"), _settings()).process(
        _image_bytes(),
        media_type="image/png",
        visual_type=VisualAssetType.CHART,
    )

    assert result.structured_output["title"] == "Revenue 2026"
    assert result.structured_output["labels"] == ["Revenue"]
    assert result.structured_output["major_trends"] == ["rising"]
    assert "major trends" in gateway.calls[0][0]


def test_table_can_be_explicitly_marked_unreadable() -> None:
    gateway = RecordingGateway(
        _analysis(
            description=None,
            readability="unreadable",
            confidence=0.2,
            title=None,
            labels=[],
            major_trends=[],
        )
    )

    result = MultimodalImageProcessor(gateway, RecordingOcr(), _settings()).process(
        _image_bytes(),
        media_type="image/png",
        visual_type=VisualAssetType.TABLE,
    )

    assert result.status is VisualProcessingStatus.UNREADABLE
    assert result.failure_reason == "vision model marked the image unreadable"
    assert result.vision_description is None


def test_blurred_or_low_detail_image_skips_vision_instead_of_inventing_details() -> None:
    gateway = RecordingGateway(_analysis())
    result = MultimodalImageProcessor(
        gateway,
        RecordingOcr(),
        _settings(multimodal_blur_variance_threshold=10_000),
    ).process(
        _image_bytes(detailed=False),
        media_type="image/png",
        visual_type=VisualAssetType.PHOTOGRAPH,
    )

    assert result.status is VisualProcessingStatus.LOW_CONFIDENCE
    assert result.confidence < 0.5
    assert result.vision_description is None
    assert result.structured_output == {"quality_reason": "blurred_or_low_detail"}
    assert gateway.calls == []


@pytest.mark.parametrize(
    ("data", "media_type", "message"),
    [
        (b"not an image", "image/png", "corrupted or unsupported"),
        (_image_bytes(), "image/jpeg", "do not match"),
        (_image_bytes(), "image/gif", "MIME type is unsupported"),
    ],
)
def test_invalid_or_mismatched_images_fail_safely(
    data: bytes,
    media_type: str,
    message: str,
) -> None:
    processor = MultimodalImageProcessor(
        RecordingGateway(_analysis()),
        RecordingOcr(),
        _settings(),
    )

    with pytest.raises(InvalidImageError, match=message):
        processor.process(data, media_type=media_type, visual_type=VisualAssetType.PHOTOGRAPH)


def test_image_pixel_limit_is_enforced_before_full_decode() -> None:
    processor = MultimodalImageProcessor(
        RecordingGateway(_analysis()),
        RecordingOcr(),
        _settings(multimodal_image_max_pixels=100),
    )

    with pytest.raises(InvalidImageError, match="pixel limit"):
        processor.process(
            _image_bytes(),
            media_type="image/png",
            visual_type=VisualAssetType.PHOTOGRAPH,
        )


@pytest.mark.parametrize("visual_type", [VisualAssetType.PDF_IMAGE, VisualAssetType.PHOTOGRAPH])
@pytest.mark.parametrize("provider_error", [ModelResponseError, ModelTimeoutError])
def test_invalid_vision_output_does_not_block_pdf_text_processing(
    visual_type: VisualAssetType,
    provider_error: type[ModelResponseError] | type[ModelTimeoutError],
) -> None:
    class InvalidOutputGateway(RecordingGateway):
        def analyze_image_structured(
            self,
            prompt: str,
            image: bytes,
            schema: type[StructuredResultT],
            *,
            media_type: str = "image/png",
        ) -> StructuredResultT:
            if provider_error is ModelTimeoutError:
                raise ModelTimeoutError("structured image analysis", attempts=3)
            raise ModelResponseError("vision enrichment unavailable")

    processor = MultimodalImageProcessor(
        InvalidOutputGateway(_analysis()), RecordingOcr("Extracted page text"), _settings()
    )
    if visual_type is VisualAssetType.PHOTOGRAPH:
        with pytest.raises(VisionProviderError):
            processor.process(_image_bytes(), media_type="image/png", visual_type=visual_type)
        return
    result = processor.process(_image_bytes(), media_type="image/png", visual_type=visual_type)
    assert result.status is VisualProcessingStatus.UNREADABLE
    assert result.ocr_text == "Extracted page text"
    assert result.vision_description is None
    assert result.confidence == 0.0
    assert result.structured_output == {
        "quality_reason": (
            "vision_timeout" if provider_error is ModelTimeoutError else "invalid_vision_output"
        )
    }
