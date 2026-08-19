"""Atomic persistence for parsed pages and traceable parent-child chunks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from packages.domain import (
    Asset,
    DocumentChildChunk,
    DocumentPage,
    DocumentParentChunk,
    DocumentVersion,
    EntityNotFoundError,
)

if TYPE_CHECKING:
    from packages.ingestion.artifact_service import PreparedAsset
    from packages.ingestion.chunking import ChunkedDocument
    from packages.ingestion.parsers import ParsedDocument


@dataclass(frozen=True, slots=True)
class ProcessingPersistenceResult:
    document_version_id: UUID
    page_count: int
    parent_count: int
    child_count: int
    asset_count: int


class DocumentProcessingRepository:
    """Replace one version's derived document graph in the current transaction."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def replace(
        self,
        *,
        parsed: ParsedDocument,
        chunked: ChunkedDocument,
        assets: tuple[PreparedAsset, ...] = (),
    ) -> ProcessingPersistenceResult:
        """Atomically replace derived records, making retries duplicate-safe."""

        self._validate_graph(parsed, chunked, assets)
        version = self._session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.workspace_id == parsed.workspace_id,
                DocumentVersion.id == parsed.document_version_id,
                DocumentVersion.document_id == parsed.document_id,
            )
        )
        if version is None:
            raise EntityNotFoundError("document version")

        self._session.execute(
            delete(DocumentPage).where(
                DocumentPage.workspace_id == parsed.workspace_id,
                DocumentPage.document_version_id == parsed.document_version_id,
            )
        )
        self._session.flush()

        pages_by_number: dict[int, DocumentPage] = {}
        for page in parsed.pages:
            stored_page = DocumentPage(
                workspace_id=page.workspace_id,
                document_version_id=page.document_version_id,
                page_number=page.page_number,
                raw_text=page.raw_text,
                normalized_text=page.normalized_text,
                width_points=page.width_points,
                height_points=page.height_points,
                extraction_method=page.extraction_method,
                text_length=len(page.normalized_text),
                text_sha256=page.text_sha256,
                parser_version=page.parser_version,
                page_metadata=page.metadata,
            )
            self._session.add(stored_page)
            pages_by_number[page.page_number] = stored_page
        self._session.flush()

        parents_by_stable_id: dict[str, DocumentParentChunk] = {}
        for parent in chunked.parents:
            stored_parent = DocumentParentChunk(
                workspace_id=parent.workspace_id,
                document_version_id=parent.document_version_id,
                document_page_id=pages_by_number[parent.page_number].id,
                stable_id=parent.stable_id,
                ordinal=parent.ordinal,
                content=parent.content,
                start_offset=parent.start_offset,
                end_offset=parent.end_offset,
                parser_version=parent.parser_version,
                chunker_version=parent.chunker_version,
            )
            self._session.add(stored_parent)
            parents_by_stable_id[parent.stable_id] = stored_parent
        self._session.flush()

        for child in chunked.children:
            model_parent = parents_by_stable_id[child.parent_stable_id]
            self._session.add(
                DocumentChildChunk(
                    workspace_id=child.workspace_id,
                    document_version_id=child.document_version_id,
                    document_page_id=pages_by_number[child.page_number].id,
                    parent_chunk_id=model_parent.id,
                    stable_id=child.stable_id,
                    ordinal=child.ordinal,
                    content=child.content,
                    start_offset=child.start_offset,
                    end_offset=child.end_offset,
                    parser_version=child.parser_version,
                    chunker_version=child.chunker_version,
                )
            )
        for asset in assets:
            self._session.add(
                Asset(
                    workspace_id=asset.workspace_id,
                    document_version_id=asset.document_version_id,
                    document_page_id=pages_by_number[asset.page_number].id,
                    kind=asset.kind,
                    object_key=asset.object_key,
                    media_type=asset.media_type,
                    sha256=asset.sha256,
                    size_bytes=asset.size_bytes,
                )
            )
        self._session.flush()
        return ProcessingPersistenceResult(
            document_version_id=parsed.document_version_id,
            page_count=len(parsed.pages),
            parent_count=len(chunked.parents),
            child_count=len(chunked.children),
            asset_count=len(assets),
        )

    @staticmethod
    def _validate_graph(
        parsed: ParsedDocument,
        chunked: ChunkedDocument,
        assets: tuple[PreparedAsset, ...],
    ) -> None:
        identity = (parsed.workspace_id, parsed.document_id, parsed.document_version_id)
        if identity != (
            chunked.workspace_id,
            chunked.document_id,
            chunked.document_version_id,
        ):
            raise ValueError("parsed and chunked document identities must match")
        if parsed.parser_version != chunked.parser_version:
            raise ValueError("parser versions must match")
        page_numbers = [page.page_number for page in parsed.pages]
        if len(page_numbers) != len(set(page_numbers)):
            raise ValueError("parsed page numbers must be unique")
        valid_pages = set(page_numbers)
        valid_parents = {parent.stable_id: parent for parent in chunked.parents}
        if len(valid_parents) != len(chunked.parents):
            raise ValueError("parent stable IDs must be unique")
        for parent in chunked.parents:
            if parent.page_number not in valid_pages:
                raise ValueError("parent chunk references an unknown page")
            if (parent.workspace_id, parent.document_id, parent.document_version_id) != identity:
                raise ValueError("parent chunk identity must match the parsed document")
        for child in chunked.children:
            prepared_parent = valid_parents.get(child.parent_stable_id)
            if prepared_parent is None:
                raise ValueError("child chunk references an unknown parent")
            if child.page_number != prepared_parent.page_number:
                raise ValueError("child and parent pages must match")
            if (child.workspace_id, child.document_id, child.document_version_id) != identity:
                raise ValueError("child chunk identity must match the parsed document")
        for asset in assets:
            if asset.page_number not in valid_pages:
                raise ValueError("asset references an unknown page")
            if (asset.workspace_id, asset.document_id, asset.document_version_id) != identity:
                raise ValueError("asset identity must match the parsed document")
            if len(asset.sha256) != 64 or asset.size_bytes < 0:
                raise ValueError("asset metadata is invalid")
