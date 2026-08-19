"""Safe text-first PDF parsing with page-level traceability."""

from __future__ import annotations

import hashlib
import io
import unicodedata

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from packages.domain import PageExtractionMethod
from packages.ingestion.errors import InvalidPdfError
from packages.ingestion.parsers.base import (
    DocumentParseRequest,
    ParsedDocument,
    ParsedPage,
)


class PdfDocumentParser:
    """Extract native PDF text and flag only insufficient pages for later OCR."""

    def __init__(self, *, parser_version: str, ocr_min_text_characters: int) -> None:
        if not parser_version.strip():
            raise ValueError("parser_version must not be blank")
        if ocr_min_text_characters <= 0:
            raise ValueError("ocr_min_text_characters must be positive")
        self._parser_version = parser_version
        self._ocr_min_text_characters = ocr_min_text_characters

    def parse(self, request: DocumentParseRequest) -> ParsedDocument:
        """Return ordered, version-owned pages or one controlled permanent error."""

        if not request.content.startswith(b"%PDF-"):
            raise InvalidPdfError("document content is not a PDF")
        try:
            reader = PdfReader(io.BytesIO(request.content), strict=True)
            if reader.is_encrypted:
                raise InvalidPdfError("encrypted PDFs are not supported")
            if not reader.pages:
                raise InvalidPdfError("PDF contains no pages")
            pages = tuple(
                self._parse_page(request, page, page_number)
                for page_number, page in enumerate(reader.pages, start=1)
            )
        except InvalidPdfError:
            raise
        except (PdfReadError, ValueError, TypeError, KeyError) as error:
            raise InvalidPdfError("PDF could not be parsed") from error
        return ParsedDocument(
            workspace_id=request.workspace_id,
            document_id=request.document_id,
            document_version_id=request.document_version_id,
            parser_version=self._parser_version,
            pages=pages,
        )

    def _parse_page(
        self,
        request: DocumentParseRequest,
        page: object,
        page_number: int,
    ) -> ParsedPage:
        try:
            raw_text = page.extract_text() or ""  # type: ignore[attr-defined]
            media_box = page.mediabox  # type: ignore[attr-defined]
            width = float(media_box.width)
            height = float(media_box.height)
            rotation = int(page.rotation or 0)  # type: ignore[attr-defined]
        except (AttributeError, TypeError, ValueError, PdfReadError) as error:
            raise InvalidPdfError("PDF page extraction failed") from error
        if width <= 0 or height <= 0:
            raise InvalidPdfError("PDF page dimensions are invalid")
        normalized = normalize_text(raw_text)
        visible_characters = sum(not character.isspace() for character in normalized)
        needs_ocr = visible_characters < self._ocr_min_text_characters
        method = PageExtractionMethod.EMPTY if not normalized else PageExtractionMethod.TEXT
        return ParsedPage(
            workspace_id=request.workspace_id,
            document_id=request.document_id,
            document_version_id=request.document_version_id,
            page_number=page_number,
            raw_text=raw_text,
            normalized_text=normalized,
            width_points=width,
            height_points=height,
            extraction_method=method,
            text_sha256=hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
            parser_version=self._parser_version,
            needs_ocr=needs_ocr,
            metadata={
                "rotation_degrees": rotation,
                "native_text_characters": visible_characters,
            },
        )


def normalize_text(text: str) -> str:
    """Normalize encoding and line endings while retaining paragraph structure."""

    normalized = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    safe = "".join(
        character
        for character in normalized
        if character in {"\n", "\t"} or not unicodedata.category(character).startswith("C")
    )
    lines = [line.rstrip() for line in safe.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    compact: list[str] = []
    for line in lines:
        if line or not compact or compact[-1]:
            compact.append(line)
    return "\n".join(compact)
