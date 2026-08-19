"""Independent PDF page-image and structured-table extraction."""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Sequence

import pdfplumber

from packages.ingestion.errors import InvalidPdfError
from packages.ingestion.parsers.base import (
    DocumentParseRequest,
    ExtractedPageImage,
    ExtractedTable,
    PageRenderer,
)
from packages.ingestion.parsers.pdf import normalize_text


class PdfPageImageExtractor:
    """Retain a source-page raster without coupling it to OCR."""

    def __init__(self, *, renderer: PageRenderer, extractor_version: str) -> None:
        if not extractor_version.strip():
            raise ValueError("extractor_version must not be blank")
        self._renderer = renderer
        self._extractor_version = extractor_version

    def extract(
        self,
        request: DocumentParseRequest,
        *,
        page_number: int,
        dpi: int,
    ) -> ExtractedPageImage:
        rendered = self._renderer.render(request, page_number=page_number, dpi=dpi)
        return ExtractedPageImage(
            workspace_id=request.workspace_id,
            document_id=request.document_id,
            document_version_id=request.document_version_id,
            page_number=rendered.page_number,
            png_bytes=rendered.png_bytes,
            width_pixels=rendered.width_pixels,
            height_pixels=rendered.height_pixels,
            sha256=hashlib.sha256(rendered.png_bytes).hexdigest(),
            extractor_version=self._extractor_version,
        )


class PdfPlumberTableExtractor:
    """Extract machine-readable PDF tables independently of page text and images."""

    def __init__(self, *, extractor_version: str) -> None:
        if not extractor_version.strip():
            raise ValueError("extractor_version must not be blank")
        self._extractor_version = extractor_version

    def extract(
        self,
        request: DocumentParseRequest,
        *,
        page_number: int,
    ) -> tuple[ExtractedTable, ...]:
        if page_number <= 0:
            raise ValueError("page_number must be positive")
        if not request.content.startswith(b"%PDF-"):
            raise InvalidPdfError("document content is not a PDF")
        try:
            with pdfplumber.open(io.BytesIO(request.content)) as document:
                if page_number > len(document.pages):
                    raise InvalidPdfError("PDF page number is out of range")
                page = document.pages[page_number - 1]
                tables = page.find_tables()
                return tuple(
                    self._build_table(request, page_number, ordinal, table)
                    for ordinal, table in enumerate(tables)
                )
        except InvalidPdfError:
            raise
        except Exception as error:
            raise InvalidPdfError("PDF table extraction failed") from error

    def _build_table(
        self,
        request: DocumentParseRequest,
        page_number: int,
        ordinal: int,
        table: object,
    ) -> ExtractedTable:
        raw_rows = table.extract()  # type: ignore[attr-defined]
        rows = _normalize_rows(raw_rows)
        bbox = tuple(float(value) for value in table.bbox)  # type: ignore[attr-defined]
        if len(bbox) != 4:
            raise InvalidPdfError("PDF table bounding box is invalid")
        canonical = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
        identity = ":".join(
            (
                str(request.workspace_id),
                str(request.document_version_id),
                str(page_number),
                str(ordinal),
                canonical,
                self._extractor_version,
            )
        )
        return ExtractedTable(
            workspace_id=request.workspace_id,
            document_id=request.document_id,
            document_version_id=request.document_version_id,
            page_number=page_number,
            ordinal=ordinal,
            stable_id=hashlib.sha256(identity.encode("utf-8")).hexdigest(),
            rows=rows,
            markdown=_to_markdown(rows),
            bounding_box=(bbox[0], bbox[1], bbox[2], bbox[3]),
            extractor_version=self._extractor_version,
        )


def _normalize_rows(rows: Sequence[Sequence[str | None]] | None) -> tuple[tuple[str, ...], ...]:
    if not rows:
        return ()
    return tuple(tuple(normalize_text(cell or "") for cell in row) for row in rows)


def _escape_markdown_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", "<br>")


def _to_markdown(rows: tuple[tuple[str, ...], ...]) -> str:
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    padded = tuple(row + ("",) * (width - len(row)) for row in rows)
    lines = [
        "| " + " | ".join(_escape_markdown_cell(cell) for cell in row) + " |" for row in padded
    ]
    separator = "| " + " | ".join("---" for _ in range(width)) + " |"
    return "\n".join((lines[0], separator, *lines[1:]))
