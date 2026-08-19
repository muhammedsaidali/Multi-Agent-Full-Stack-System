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
