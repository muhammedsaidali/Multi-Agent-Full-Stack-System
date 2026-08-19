"""Provider-neutral document parser records and contract."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from packages.domain import PageExtractionMethod


@dataclass(frozen=True, slots=True)
class DocumentParseRequest:
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    content: bytes


@dataclass(frozen=True, slots=True)
class ParsedPage:
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    page_number: int
    raw_text: str
    normalized_text: str
    width_points: float
    height_points: float
    extraction_method: PageExtractionMethod
    text_sha256: str
    parser_version: str
    needs_ocr: bool
    metadata: dict[str, object]


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    parser_version: str
    pages: tuple[ParsedPage, ...]


@dataclass(frozen=True, slots=True)
class RenderedPage:
    page_number: int
    png_bytes: bytes
    width_pixels: int
    height_pixels: int


@dataclass(frozen=True, slots=True)
class ExtractedPageImage:
    """One retained page raster with deterministic content identity."""

    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    page_number: int
    png_bytes: bytes
    width_pixels: int
    height_pixels: int
    sha256: str
    extractor_version: str


@dataclass(frozen=True, slots=True)
class ExtractedTable:
    """Structured table content tied to one exact source page."""

    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    page_number: int
    ordinal: int
    stable_id: str
    rows: tuple[tuple[str, ...], ...]
    markdown: str
    bounding_box: tuple[float, float, float, float]
    extractor_version: str


class DocumentParser(Protocol):
    def parse(self, request: DocumentParseRequest) -> ParsedDocument:
        """Parse one immutable document version into ordered source pages."""


class PageRenderer(Protocol):
    def render(
        self,
        request: DocumentParseRequest,
        *,
        page_number: int,
        dpi: int,
    ) -> RenderedPage:
        """Rasterize exactly one source page for extraction or retention."""


class OcrEngine(Protocol):
    def extract_text(self, image_bytes: bytes, *, languages: str) -> str:
        """Return UTF-8 text recognized from one rendered page image."""


class PageImageExtractor(Protocol):
    def extract(
        self,
        request: DocumentParseRequest,
        *,
        page_number: int,
        dpi: int,
    ) -> ExtractedPageImage:
        """Return one independently retained page raster."""


class TableExtractor(Protocol):
    def extract(
        self,
        request: DocumentParseRequest,
        *,
        page_number: int,
    ) -> tuple[ExtractedTable, ...]:
        """Return ordered structured tables from exactly one source page."""
