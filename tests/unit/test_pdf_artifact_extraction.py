"""Phase 06 PDF page-image and structured-table extraction tests."""

from __future__ import annotations

import hashlib
import io
from uuid import uuid4

import pytest
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from packages.ingestion import (
    DocumentParseRequest,
    InvalidPdfError,
    PdfiumPageRenderer,
    PdfPageImageExtractor,
    PdfPlumberTableExtractor,
)


def make_request(content: bytes) -> DocumentParseRequest:
    return DocumentParseRequest(
        workspace_id=uuid4(),
        document_id=uuid4(),
        document_version_id=uuid4(),
        content=content,
    )


def make_table_pdf() -> bytes:
    output = io.BytesIO()
    document = SimpleDocTemplate(output, pagesize=letter)
    styles = getSampleStyleSheet()
    table = Table(
        [
            ["Name", "Café | total", "Status"],
            ["Alpha", "42", "Ready"],
            ["Beta", "17", "Review"],
        ],
        colWidths=(1.5 * inch, 1.5 * inch, 1.5 * inch),
    )
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 1, "black"),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ]
        )
    )
    document.build(
        [
            Paragraph("Quarterly results", styles["Heading1"]),
            Spacer(1, 12),
            table,
        ]
    )
    return output.getvalue()


def test_page_image_is_extracted_independently_with_exact_source_identity() -> None:
    request = make_request(make_table_pdf())
    extractor = PdfPageImageExtractor(
        renderer=PdfiumPageRenderer(),
        extractor_version="pdfium-page-image-v1",
    )

    image = extractor.extract(request, page_number=1, dpi=144)

    assert image.workspace_id == request.workspace_id
    assert image.document_id == request.document_id
    assert image.document_version_id == request.document_version_id
    assert image.page_number == 1
    assert image.png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    assert image.width_pixels == 1224
    assert image.height_pixels == 1584
    assert image.sha256 == hashlib.sha256(image.png_bytes).hexdigest()


def test_table_extraction_preserves_rows_page_location_and_stable_identity() -> None:
    request = make_request(make_table_pdf())
    extractor = PdfPlumberTableExtractor(extractor_version="pdfplumber-v1")

    first = extractor.extract(request, page_number=1)
    second = extractor.extract(request, page_number=1)

    assert len(first) == 1
    assert first == second
    table = first[0]
    assert table.document_version_id == request.document_version_id
    assert table.page_number == 1
    assert table.ordinal == 0
    assert table.rows == (
        ("Name", "Café | total", "Status"),
        ("Alpha", "42", "Ready"),
        ("Beta", "17", "Review"),
    )
    assert "Café \\| total" in table.markdown
    assert len(table.stable_id) == 64
    assert all(value >= 0 for value in table.bounding_box)


def test_page_without_tables_returns_empty_collection() -> None:
    output = io.BytesIO()
    document = SimpleDocTemplate(output, pagesize=letter)
    document.build([Paragraph("Plain prose only.", getSampleStyleSheet()["BodyText"])])

    tables = PdfPlumberTableExtractor(extractor_version="pdfplumber-v1").extract(
        make_request(output.getvalue()),
        page_number=1,
    )

    assert tables == ()


@pytest.mark.parametrize("page_number", [0, -1])
def test_table_extraction_rejects_non_positive_page_numbers(page_number: int) -> None:
    with pytest.raises(ValueError, match="page_number must be positive"):
        PdfPlumberTableExtractor(extractor_version="pdfplumber-v1").extract(
            make_request(make_table_pdf()),
            page_number=page_number,
        )


def test_table_extraction_wraps_invalid_pdf_and_out_of_range_page() -> None:
    extractor = PdfPlumberTableExtractor(extractor_version="pdfplumber-v1")
    with pytest.raises(InvalidPdfError, match="not a PDF"):
        extractor.extract(make_request(b"not-pdf"), page_number=1)
    with pytest.raises(InvalidPdfError, match="out of range"):
        extractor.extract(make_request(make_table_pdf()), page_number=2)


@pytest.mark.parametrize("extractor", [PdfPlumberTableExtractor, None])
def test_artifact_extractors_require_version(extractor: object) -> None:
    if extractor is PdfPlumberTableExtractor:
        with pytest.raises(ValueError, match="must not be blank"):
            PdfPlumberTableExtractor(extractor_version=" ")
    else:
        with pytest.raises(ValueError, match="must not be blank"):
            PdfPageImageExtractor(renderer=PdfiumPageRenderer(), extractor_version=" ")
