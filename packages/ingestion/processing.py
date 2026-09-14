"""Real parsing, artifact extraction, and chunk persistence stage handlers."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from threading import RLock
from uuid import UUID

from sqlalchemy import select

from packages.domain import DocumentVersion, IngestionStage
from packages.ingestion.artifact_service import DocumentArtifactService, PreparedAsset
from packages.ingestion.chunking import DocumentChunker
from packages.ingestion.errors import PermanentIngestionError, SourceStorageError
from packages.ingestion.parsers import (
    DocumentParser,
    DocumentParseRequest,
    ParsedDocument,
)
from packages.ingestion.pipeline import StageContext, StageHandler
from packages.storage import (
    ObjectNotFoundError,
    ObjectStorage,
    ObjectStorageError,
    SessionFactory,
    session_scope,
)
from packages.storage.repositories import DocumentProcessingRepository


@dataclass(slots=True)
class _ProcessingState:
    request: DocumentParseRequest
    parsed: ParsedDocument
    assets: tuple[PreparedAsset, ...] | None = None


@dataclass(frozen=True, slots=True)
class _LoadedSource:
    request: DocumentParseRequest
    media_type: str


class DocumentProcessingStageHandlers:
    """Coordinate restart-safe Phase 06 work across durable worker stages."""

    def __init__(
        self,
        session_factory: SessionFactory,
        storage: ObjectStorage,
        *,
        parser: DocumentParser,
        artifact_service: DocumentArtifactService,
        chunker: DocumentChunker,
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._parser = parser
        self._artifact_service = artifact_service
        self._chunker = chunker
        self._states: dict[UUID, _ProcessingState] = {}
        self._lock = RLock()

    def as_mapping(self) -> Mapping[IngestionStage, StageHandler]:
        return {
            IngestionStage.PARSING: self.parse,
            IngestionStage.EXTRACTING: self.extract,
            IngestionStage.CHUNKING: self.chunk,
        }

    def parse(self, context: StageContext) -> None:
        source = self._load_source(context)
        if source.media_type.startswith("image/"):
            parsed = ParsedDocument(
                workspace_id=context.workspace_id,
                document_id=context.document_id,
                document_version_id=context.document_version_id,
                parser_version="image-source-v1",
                pages=(),
            )
        else:
            parsed = self._parser.parse(source.request)
        with self._lock:
            self._states[context.job_id] = _ProcessingState(
                request=source.request,
                parsed=parsed,
            )

    def extract(self, context: StageContext) -> None:
        state = self._get_or_parse(context)
        assets = self._artifact_service.extract_and_store(
            state.request,
            page_numbers=tuple(page.page_number for page in state.parsed.pages),
        )
        with self._lock:
            state.assets = assets

    def chunk(self, context: StageContext) -> None:
        state = self._get_or_extract(context)
        chunked = self._chunker.chunk(state.parsed)
        with session_scope(self._session_factory) as session:
            DocumentProcessingRepository(session).replace(
                parsed=state.parsed,
                chunked=chunked,
                assets=state.assets or (),
            )
        with self._lock:
            self._states.pop(context.job_id, None)

    def _get_or_parse(self, context: StageContext) -> _ProcessingState:
        with self._lock:
            state = self._states.get(context.job_id)
        if state is None:
            self.parse(context)
            with self._lock:
                state = self._states[context.job_id]
        return state

    def _get_or_extract(self, context: StageContext) -> _ProcessingState:
        state = self._get_or_parse(context)
        if state.assets is None:
            self.extract(context)
            with self._lock:
                state = self._states[context.job_id]
        return state

    def _load_source(self, context: StageContext) -> _LoadedSource:
        with session_scope(self._session_factory) as session:
            version = session.scalar(
                select(DocumentVersion).where(
                    DocumentVersion.workspace_id == context.workspace_id,
                    DocumentVersion.document_id == context.document_id,
                    DocumentVersion.id == context.document_version_id,
                )
            )
            if version is None or not version.object_key:
                raise PermanentIngestionError("uploaded document version was not found")
            object_key = version.object_key
            media_type = version.media_type or "application/octet-stream"
        try:
            content = self._storage.download(object_key)
        except ObjectNotFoundError as error:
            raise PermanentIngestionError("uploaded document source was not found") from error
        except ObjectStorageError as error:
            raise SourceStorageError(
                "uploaded document source is temporarily unavailable"
            ) from error
        return _LoadedSource(
            request=DocumentParseRequest(
                workspace_id=context.workspace_id,
                document_id=context.document_id,
                document_version_id=context.document_version_id,
                content=content,
            ),
            media_type=media_type,
        )
