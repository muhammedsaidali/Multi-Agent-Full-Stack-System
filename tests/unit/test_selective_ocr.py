"""TC-6.2 and TC-6.3 selective OCR and page-rendering tests."""

from __future__ import annotations

import io
from uuid import UUID

import pytest
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from packages.domain import PageExtractionMethod
from packages.ingestion import (
    DocumentParseRequest,
    InvalidPdfError,
    OcrProviderError,
    PdfDocumentParser,
    PdfiumPageRenderer,
    SelectiveOcrDocumentParser,
    TesseractOcrEngine,
)

WORKSPACE_ID = UUID("00000000-0000-0000-0000-000000000011")
DOCUMENT_ID = UUID("00000000-0000-0000-0000-000000000012")
VERSION_ID = UUID("00000000-0000-0000-0000-000000000013")


def make_pdf(*, native_first_page: bool) -> bytes:
    scanned = Image.new("RGB", (800, 240), "white")
    ImageDraw.Draw(scanned).text((40, 80), "SCANNED PAGE TEXT", fill="black")
    image_stream = io.BytesIO()
    scanned.save(image_stream, format="PNG")
    image_stream.seek(0)

    output = io.BytesIO()
    pdf = canvas.Canvas(output, pagesize=(612, 792))
    if native_first_page:
        pdf.drawString(72, 720, "Native text page with enough readable characters")
        pdf.showPage()
    pdf.drawImage(ImageReader(image_stream), 72, 500, width=468, height=140)
    pdf.showPage()
    pdf.save()
    return output.getvalue()


def request(content: bytes) -> DocumentParseRequest:
    return DocumentParseRequest(
        workspace_id=WORKSPACE_ID,
        document_id=DOCUMENT_ID,
        document_version_id=VERSION_ID,
        content=content,
    )


class RecordingOcr:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls: list[tuple[bytes, str]] = []

    def extract_text(self, image_bytes: bytes, *, languages: str) -> str:
        self.calls.append((image_bytes, languages))
        return self.text


class RecordingRenderer:
    def __init__(self) -> None:
        self.delegate = PdfiumPageRenderer()
        self.pages: list[int] = []

    def render(
        self,
        parse_request: DocumentParseRequest,
        *,
        page_number: int,
        dpi: int,
    ):
        self.pages.append(page_number)
        return self.delegate.render(parse_request, page_number=page_number, dpi=dpi)


def parser(renderer: RecordingRenderer, ocr: RecordingOcr) -> SelectiveOcrDocumentParser:
    return SelectiveOcrDocumentParser(
        PdfDocumentParser(parser_version="pdf-v1", ocr_min_text_characters=20),
        renderer,
        ocr,
        languages="eng",
        render_dpi=144,
    )


def test_scanned_pdf_is_rendered_and_replaced_with_readable_ocr_text() -> None:
    renderer = RecordingRenderer()
    ocr = RecordingOcr("Readable scanned text\nSecond line")

    parsed = parser(renderer, ocr).parse(request(make_pdf(native_first_page=False)))

    assert renderer.pages == [1]
    assert len(ocr.calls) == 1
    assert ocr.calls[0][0].startswith(b"\x89PNG\r\n\x1a\n")
    assert ocr.calls[0][1] == "eng"
    page = parsed.pages[0]
    assert page.extraction_method is PageExtractionMethod.OCR
    assert page.normalized_text == "Readable scanned text\nSecond line"
    assert page.needs_ocr is False
    assert page.metadata["ocr_applied"] is True
    assert page.metadata["render_width_pixels"] == 1224
    assert page.metadata["render_height_pixels"] == 1584


def test_mixed_pdf_uses_ocr_only_for_the_scanned_page() -> None:
    renderer = RecordingRenderer()
    ocr = RecordingOcr("OCR text from page two")

    parsed = parser(renderer, ocr).parse(request(make_pdf(native_first_page=True)))

    assert renderer.pages == [2]
    assert parsed.pages[0].extraction_method is PageExtractionMethod.TEXT
    assert "Native text page" in parsed.pages[0].normalized_text
    assert parsed.pages[1].extraction_method is PageExtractionMethod.OCR
    assert parsed.pages[1].normalized_text == "OCR text from page two"


def test_blank_ocr_result_keeps_empty_page_without_repeated_ocr_flag() -> None:
    renderer = RecordingRenderer()
    ocr = RecordingOcr(" \n")

    page = parser(renderer, ocr).parse(request(make_pdf(native_first_page=False))).pages[0]

    assert page.extraction_method is PageExtractionMethod.EMPTY
    assert page.normalized_text == ""
    assert page.needs_ocr is False
    assert page.metadata["ocr_applied"] is True


def test_pdfium_renderer_rejects_invalid_page_requests() -> None:
    renderer = PdfiumPageRenderer()
    parse_request = request(make_pdf(native_first_page=False))

    with pytest.raises(ValueError, match="page_number"):
        renderer.render(parse_request, page_number=0, dpi=150)
    with pytest.raises(ValueError, match="dpi"):
        renderer.render(parse_request, page_number=1, dpi=601)
    with pytest.raises(InvalidPdfError, match="out of range"):
        renderer.render(parse_request, page_number=2, dpi=150)


def test_tesseract_adapter_passes_rgb_image_language_and_timeout() -> None:
    observed: list[tuple[str, str, float]] = []

    def recognize(image: Image.Image, languages: str, timeout: float) -> str:
        observed.append((image.mode, languages, timeout))
        return "recognized"

    rendered = PdfiumPageRenderer().render(
        request(make_pdf(native_first_page=False)),
        page_number=1,
        dpi=72,
    )
    engine = TesseractOcrEngine(timeout_seconds=3.5, recognizer=recognize)

    assert engine.extract_text(rendered.png_bytes, languages="eng+ara") == "recognized"
    assert observed == [("RGB", "eng+ara", 3.5)]


def test_tesseract_adapter_wraps_invalid_images_and_provider_failures() -> None:
    engine = TesseractOcrEngine(timeout_seconds=1)
    with pytest.raises(InvalidPdfError, match="image is invalid"):
        engine.extract_text(b"not-an-image", languages="eng")

    def fail(_image: Image.Image, _languages: str, _timeout: float) -> str:
        raise RuntimeError("provider internals")

    rendered = PdfiumPageRenderer().render(
        request(make_pdf(native_first_page=False)),
        page_number=1,
        dpi=72,
    )
    unavailable = TesseractOcrEngine(timeout_seconds=1, recognizer=fail)
    with pytest.raises(OcrProviderError, match="OCR provider failed"):
        unavailable.extract_text(rendered.png_bytes, languages="eng")


@pytest.mark.parametrize(
    ("languages", "dpi"),
    [("", 150), ("eng", 71), ("eng", 601)],
)
def test_selective_ocr_configuration_is_validated(languages: str, dpi: int) -> None:
    with pytest.raises(ValueError):
        SelectiveOcrDocumentParser(
            PdfDocumentParser(parser_version="pdf-v1", ocr_min_text_characters=20),
            PdfiumPageRenderer(),
            RecordingOcr("text"),
            languages=languages,
            render_dpi=dpi,
        )
