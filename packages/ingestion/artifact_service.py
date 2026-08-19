"""Extract and durably retain page images and structured table assets."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from uuid import UUID

from packages.domain import AssetKind
from packages.ingestion.errors import ArtifactStorageError
from packages.ingestion.parsers import (
    DocumentParseRequest,
    ExtractedTable,
    PageImageExtractor,
    TableExtractor,
)
from packages.storage import ObjectStorage, ObjectStorageError


@dataclass(frozen=True, slots=True)
class PreparedAsset:
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    page_number: int
    kind: AssetKind
    object_key: str
    media_type: str
    sha256: str
    size_bytes: int


class DocumentArtifactService:
    """Extract each artifact type independently and store it under stable keys."""

    def __init__(
        self,
        storage: ObjectStorage,
        *,
        page_image_extractor: PageImageExtractor,
        table_extractor: TableExtractor,
        render_dpi: int,
    ) -> None:
        if render_dpi < 72 or render_dpi > 600:
            raise ValueError("render_dpi must be between 72 and 600")
        self._storage = storage
        self._page_image_extractor = page_image_extractor
        self._table_extractor = table_extractor
        self._render_dpi = render_dpi

    def extract_and_store(
        self,
        request: DocumentParseRequest,
        *,
        page_numbers: tuple[int, ...],
    ) -> tuple[PreparedAsset, ...]:
        if len(page_numbers) != len(set(page_numbers)):
            raise ValueError("page_numbers must be unique")
        assets: list[PreparedAsset] = []
        try:
            for page_number in page_numbers:
                if page_number <= 0:
                    raise ValueError("page_numbers must be positive")
                page_image = self._page_image_extractor.extract(
                    request,
                    page_number=page_number,
                    dpi=self._render_dpi,
                )
                image_key = _asset_key(request, page_number, "page.png")
                image = self._storage.upload(
                    key=image_key,
                    data=page_image.png_bytes,
                    content_type="image/png",
                )
                assets.append(
                    PreparedAsset(
                        workspace_id=request.workspace_id,
                        document_id=request.document_id,
                        document_version_id=request.document_version_id,
                        page_number=page_number,
                        kind=AssetKind.PAGE_IMAGE,
                        object_key=image.key,
                        media_type=image.content_type,
                        sha256=page_image.sha256,
                        size_bytes=image.size_bytes,
                    )
                )
                for table in self._table_extractor.extract(request, page_number=page_number):
                    table_bytes = _serialize_table(table).encode("utf-8")
                    table_key = _asset_key(request, page_number, f"table-{table.ordinal}.json")
                    stored_table = self._storage.upload(
                        key=table_key,
                        data=table_bytes,
                        content_type="application/json",
                    )
                    assets.append(
                        PreparedAsset(
                            workspace_id=request.workspace_id,
                            document_id=request.document_id,
                            document_version_id=request.document_version_id,
                            page_number=page_number,
                            kind=AssetKind.TABLE,
                            object_key=stored_table.key,
                            media_type=stored_table.content_type,
                            sha256=hashlib.sha256(table_bytes).hexdigest(),
                            size_bytes=stored_table.size_bytes,
                        )
                    )
        except ObjectStorageError as error:
            raise ArtifactStorageError("derived artifact storage failed") from error
        return tuple(assets)


def _asset_key(request: DocumentParseRequest, page_number: int, filename: str) -> str:
    return (
        f"workspaces/{request.workspace_id}/documents/{request.document_id}/"
        f"versions/{request.document_version_id}/pages/{page_number}/{filename}"
    )


def _serialize_table(table: ExtractedTable) -> str:
    payload = {
        "workspace_id": str(table.workspace_id),
        "document_id": str(table.document_id),
        "document_version_id": str(table.document_version_id),
        "page_number": table.page_number,
        "ordinal": table.ordinal,
        "stable_id": table.stable_id,
        "rows": table.rows,
        "markdown": table.markdown,
        "bounding_box": table.bounding_box,
        "extractor_version": table.extractor_version,
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
