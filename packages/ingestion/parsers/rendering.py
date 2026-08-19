"""PDFium page rendering behind the application-owned renderer contract."""

from __future__ import annotations

import io

import pypdfium2 as pdfium

from packages.ingestion.errors import InvalidPdfError
from packages.ingestion.parsers.base import DocumentParseRequest, RenderedPage


class PdfiumPageRenderer:
    """Render one bounded PDF page to a PNG using PDFium."""

    def render(
        self,
        request: DocumentParseRequest,
        *,
        page_number: int,
        dpi: int,
    ) -> RenderedPage:
        if page_number <= 0:
            raise ValueError("page_number must be positive")
        if dpi < 72 or dpi > 600:
            raise ValueError("dpi must be between 72 and 600")
        try:
            document = pdfium.PdfDocument(request.content)
            try:
                if page_number > len(document):
                    raise InvalidPdfError("PDF page number is out of range")
                page = document[page_number - 1]
                try:
                    bitmap = page.render(
                        scale=dpi / 72,
                        rev_byteorder=True,
                        maybe_alpha=True,
                    )
                    try:
                        image = bitmap.to_pil()
                        output = io.BytesIO()
                        image.save(output, format="PNG")
                        width, height = image.size
                    finally:
                        bitmap.close()
                finally:
                    page.close()
            finally:
                document.close()
        except InvalidPdfError:
            raise
        except Exception as error:
            raise InvalidPdfError("PDF page rendering failed") from error
        return RenderedPage(
            page_number=page_number,
            png_bytes=output.getvalue(),
            width_pixels=width,
            height_pixels=height,
        )
