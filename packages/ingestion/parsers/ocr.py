"""Selective per-page OCR orchestration and Tesseract adapter."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable
from dataclasses import replace
from typing import cast

import pytesseract
from PIL import Image, UnidentifiedImageError

from packages.domain import PageExtractionMethod
from packages.ingestion.errors import InvalidPdfError, OcrProviderError
from packages.ingestion.parsers.base import (
    DocumentParser,
    DocumentParseRequest,
    OcrEngine,
    PageRenderer,
    ParsedDocument,
    ParsedPage,
)
from packages.ingestion.parsers.pdf import normalize_text

Recognizer = Callable[[Image.Image, str, float], str]


def _recognize_with_tesseract(image: Image.Image, languages: str, timeout: float) -> str:
    return cast(
        str,
        pytesseract.image_to_string(
            image,
            lang=languages,
            config="--psm 6",
            timeout=timeout,
        ),
    )


class TesseractOcrEngine:
    """Recognize a rendered page with a bounded local Tesseract process."""

    def __init__(
        self,
        *,
        timeout_seconds: float,
        recognizer: Recognizer | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self._timeout_seconds = timeout_seconds
        self._recognizer = recognizer or _recognize_with_tesseract

    def extract_text(self, image_bytes: bytes, *, languages: str) -> str:
        if not languages.strip():
            raise ValueError("languages must not be blank")
        try:
            with Image.open(io.BytesIO(image_bytes)) as source:
                image = source.convert("RGB")
            return self._recognizer(image, languages, self._timeout_seconds)
        except UnidentifiedImageError as error:
            raise InvalidPdfError("rendered page image is invalid") from error
        except (
            pytesseract.TesseractError,
            pytesseract.TesseractNotFoundError,
            RuntimeError,
        ) as error:
            raise OcrProviderError("OCR provider failed") from error


class SelectiveOcrDocumentParser:
    """OCR only native pages explicitly classified as insufficient."""

    def __init__(
        self,
        native_parser: DocumentParser,
        renderer: PageRenderer,
        ocr_engine: OcrEngine,
        *,
        languages: str,
        render_dpi: int,
    ) -> None:
        if not languages.strip():
            raise ValueError("languages must not be blank")
        if render_dpi < 72 or render_dpi > 600:
            raise ValueError("render_dpi must be between 72 and 600")
        self._native_parser = native_parser
        self._renderer = renderer
        self._ocr_engine = ocr_engine
        self._languages = languages
        self._render_dpi = render_dpi

    def parse(self, request: DocumentParseRequest) -> ParsedDocument:
        native = self._native_parser.parse(request)
        pages = tuple(
            self._apply_ocr(request, page) if page.needs_ocr else page for page in native.pages
        )
        return replace(native, pages=pages)

    def _apply_ocr(self, request: DocumentParseRequest, page: ParsedPage) -> ParsedPage:
        rendered = self._renderer.render(
            request,
            page_number=page.page_number,
            dpi=self._render_dpi,
        )
        ocr_text = self._ocr_engine.extract_text(
            rendered.png_bytes,
            languages=self._languages,
        )
        normalized_ocr = normalize_text(ocr_text)
        metadata = {
            **page.metadata,
            "ocr_applied": True,
            "ocr_languages": self._languages,
            "ocr_text_characters": sum(not char.isspace() for char in normalized_ocr),
            "render_width_pixels": rendered.width_pixels,
            "render_height_pixels": rendered.height_pixels,
        }
        if not normalized_ocr:
            return replace(page, needs_ocr=False, metadata=metadata)
        return replace(
            page,
            raw_text=ocr_text,
            normalized_text=normalized_ocr,
            extraction_method=PageExtractionMethod.OCR,
            text_sha256=hashlib.sha256(normalized_ocr.encode("utf-8")).hexdigest(),
            needs_ocr=False,
            metadata=metadata,
        )
