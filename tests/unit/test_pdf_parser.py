"""TC-6.1, TC-6.6, and TC-6.10 text-first PDF parser tests."""

from __future__ import annotations

import io
from uuid import UUID

import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from packages.domain import PageExtractionMethod
from packages.ingestion import (
    DocumentParseRequest,
    InvalidPdfError,
    PdfDocumentParser,
    normalize_text,
)

WORKSPACE_ID = UUID("00000000-0000-0000-0000-000000000001")
DOCUMENT_ID = UUID("00000000-0000-0000-0000-000000000002")
VERSION_ID = UUID("00000000-0000-0000-0000-000000000003")


def make_pdf(*page_texts: str) -> bytes:
    stream = io.BytesIO()
    pdf = canvas.Canvas(stream, pagesize=(612, 792))
    for text in page_texts:
        if text:
            text_object = pdf.beginText(72, 720)
            for line in text.split("\n"):
                text_object.textLine(line)
            pdf.drawText(text_object)
        pdf.showPage()
    pdf.save()
    return stream.getvalue()


def request(content: bytes) -> DocumentParseRequest:
    return DocumentParseRequest(
        workspace_id=WORKSPACE_ID,
        document_id=DOCUMENT_ID,
        document_version_id=VERSION_ID,
        content=content,
    )


def test_text_pdf_preserves_page_identity_dimensions_and_text() -> None:
    parser = PdfDocumentParser(parser_version="pdf-v1", ocr_min_text_characters=10)

    parsed = parser.parse(request(make_pdf("Heading\nFirst page body", "Second page body")))

    assert parsed.workspace_id == WORKSPACE_ID
    assert parsed.document_id == DOCUMENT_ID
    assert parsed.document_version_id == VERSION_ID
    assert parsed.parser_version == "pdf-v1"
    assert [page.page_number for page in parsed.pages] == [1, 2]
    assert all(page.document_version_id == VERSION_ID for page in parsed.pages)
    assert all(page.width_points == 612 for page in parsed.pages)
    assert all(page.height_points == 792 for page in parsed.pages)
    assert all(page.extraction_method is PageExtractionMethod.TEXT for page in parsed.pages)
    assert parsed.pages[0].normalized_text == "Heading\nFirst page body"
    assert all(len(page.text_sha256) == 64 for page in parsed.pages)
    assert all(page.needs_ocr is False for page in parsed.pages)


def test_empty_and_short_pages_are_flagged_for_selective_ocr() -> None:
    parser = PdfDocumentParser(parser_version="pdf-v1", ocr_min_text_characters=10)

    parsed = parser.parse(request(make_pdf("", "short")))

    empty, short = parsed.pages
    assert empty.extraction_method is PageExtractionMethod.EMPTY
    assert empty.normalized_text == ""
    assert empty.needs_ocr
    assert short.extraction_method is PageExtractionMethod.TEXT
    assert short.needs_ocr


def test_normalization_preserves_unicode_and_paragraph_structure() -> None:
    source = "\x00  Cafe\u0301  \r\n\r\n\r\nالعربية\t日本語  \r\n"  # noqa: RUF001

    normalized = normalize_text(source)

    assert normalized == "  Café\n\nالعربية\t日本語"  # noqa: RUF001
    assert "العربية" in normalized
    assert "日本語" in normalized


def test_non_pdf_and_corrupted_pdf_are_permanent_controlled_errors() -> None:
    parser = PdfDocumentParser(parser_version="pdf-v1", ocr_min_text_characters=10)

    with pytest.raises(InvalidPdfError, match="not a PDF"):
        parser.parse(request(b"not-a-pdf"))
    with pytest.raises(InvalidPdfError, match="could not be parsed"):
        parser.parse(request(b"%PDF-1.7\ncorrupted"))


def test_encrypted_pdf_is_rejected_without_exposing_library_details() -> None:
    source = PdfReader(io.BytesIO(make_pdf("secret")))
    writer = PdfWriter()
    for page in source.pages:
        writer.add_page(page)
    writer.encrypt("password")
    stream = io.BytesIO()
    writer.write(stream)

    parser = PdfDocumentParser(parser_version="pdf-v1", ocr_min_text_characters=10)

    with pytest.raises(InvalidPdfError, match="encrypted PDFs are not supported"):
        parser.parse(request(stream.getvalue()))


@pytest.mark.parametrize(
    ("parser_version", "threshold"),
    [("", 10), ("pdf-v1", 0)],
)
def test_parser_configuration_is_validated(parser_version: str, threshold: int) -> None:
    with pytest.raises(ValueError):
        PdfDocumentParser(
            parser_version=parser_version,
            ocr_min_text_characters=threshold,
        )
