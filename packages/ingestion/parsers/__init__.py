"""Traceable source-parser contracts and implementations."""

from packages.ingestion.parsers.base import (
    DocumentParser,
    DocumentParseRequest,
    OcrEngine,
    PageRenderer,
    ParsedDocument,
    ParsedPage,
    RenderedPage,
)
from packages.ingestion.parsers.ocr import SelectiveOcrDocumentParser, TesseractOcrEngine
from packages.ingestion.parsers.pdf import PdfDocumentParser, normalize_text
from packages.ingestion.parsers.rendering import PdfiumPageRenderer

__all__ = [
    "DocumentParseRequest",
    "DocumentParser",
    "OcrEngine",
    "PageRenderer",
    "ParsedDocument",
    "ParsedPage",
    "PdfDocumentParser",
    "PdfiumPageRenderer",
    "RenderedPage",
    "SelectiveOcrDocumentParser",
    "TesseractOcrEngine",
    "normalize_text",
]
