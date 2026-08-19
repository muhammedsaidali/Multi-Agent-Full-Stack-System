"""Phase 06 durable page-image and table asset service tests."""

from __future__ import annotations

import io
import json
from uuid import uuid4

import pytest
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

from packages.domain import AssetKind
from packages.ingestion import (
    ArtifactStorageError,
    DocumentArtifactService,
    DocumentParseRequest,
    PdfiumPageRenderer,
    PdfPageImageExtractor,
    PdfPlumberTableExtractor,
)
from packages.storage import InMemoryObjectStorage, ObjectStorageError


def make_request() -> DocumentParseRequest:
    output = io.BytesIO()
    document = SimpleDocTemplate(output, pagesize=letter)
    table = Table([["City", "Value"], ["Zürich", "12"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, "black")]))
    document.build([table])
    return DocumentParseRequest(
        workspace_id=uuid4(),
        document_id=uuid4(),
        document_version_id=uuid4(),
        content=output.getvalue(),
    )


def make_service(storage: InMemoryObjectStorage) -> DocumentArtifactService:
    return DocumentArtifactService(
        storage,
        page_image_extractor=PdfPageImageExtractor(
            renderer=PdfiumPageRenderer(),
            extractor_version="pdfium-page-image-v1",
        ),
        table_extractor=PdfPlumberTableExtractor(extractor_version="pdfplumber-v1"),
        render_dpi=96,
    )


def test_page_image_and_table_are_stored_separately_with_source_metadata() -> None:
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test")
    request = make_request()

    assets = make_service(storage).extract_and_store(request, page_numbers=(1,))

    assert [asset.kind for asset in assets] == [AssetKind.PAGE_IMAGE, AssetKind.TABLE]
    image, table = assets
    assert image.page_number == table.page_number == 1
    assert image.object_key.endswith("/pages/1/page.png")
    assert storage.download(image.object_key).startswith(b"\x89PNG")
    payload = json.loads(storage.download(table.object_key))
    assert table.object_key.endswith("/pages/1/table-0.json")
    assert payload["document_version_id"] == str(request.document_version_id)
    assert payload["page_number"] == 1
    assert payload["rows"] == [["City", "Value"], ["Zürich", "12"]]


def test_retry_overwrites_stable_keys_without_duplicate_objects() -> None:
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test")
    request = make_request()
    service = make_service(storage)

    first = service.extract_and_store(request, page_numbers=(1,))
    second = service.extract_and_store(request, page_numbers=(1,))

    assert first == second
    assert all(storage.exists(asset.object_key) for asset in second)


@pytest.mark.parametrize("page_numbers", [(0,), (-1,), (1, 1)])
def test_invalid_page_selection_is_rejected(page_numbers: tuple[int, ...]) -> None:
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test")
    with pytest.raises(ValueError):
        make_service(storage).extract_and_store(make_request(), page_numbers=page_numbers)


def test_storage_failure_is_classified_as_transient() -> None:
    class FailingStorage(InMemoryObjectStorage):
        def upload(self, *, key: str, data: bytes, content_type: str):  # type: ignore[no-untyped-def]
            raise ObjectStorageError("offline")

    storage = FailingStorage(bucket="tests", signing_key=b"test")

    with pytest.raises(ArtifactStorageError, match="storage failed"):
        make_service(storage).extract_and_store(make_request(), page_numbers=(1,))
