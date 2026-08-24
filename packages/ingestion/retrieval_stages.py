"""Durable ingestion-stage projection of relational evidence into Qdrant."""

from __future__ import annotations

from collections.abc import Mapping

from packages.domain import EntityNotFoundError, IngestionStage
from packages.ingestion.errors import PermanentIngestionError, RetrievalIndexingError
from packages.ingestion.pipeline import StageContext, StageHandler
from packages.retrieval.indexing import (
    DenseEvidenceEncoder,
    EvidenceIndexingService,
    EvidenceVectorStore,
    SparseEvidenceEncoder,
)
from packages.storage import InvalidRetrievalVectorError, SessionFactory, session_scope


class RetrievalIndexingStageHandlers:
    """Run an idempotent version rebuild during the worker indexing stage."""

    def __init__(
        self,
        session_factory: SessionFactory,
        store: EvidenceVectorStore,
        *,
        dense_encoder: DenseEvidenceEncoder,
        sparse_encoder: SparseEvidenceEncoder,
    ) -> None:
        self._session_factory = session_factory
        self._store = store
        self._dense_encoder = dense_encoder
        self._sparse_encoder = sparse_encoder

    def as_mapping(self) -> Mapping[IngestionStage, StageHandler]:
        return {IngestionStage.INDEXING: self.index}

    def index(self, context: StageContext) -> None:
        try:
            with session_scope(self._session_factory) as session:
                EvidenceIndexingService(
                    session,
                    self._store,
                    dense_encoder=self._dense_encoder,
                    sparse_encoder=self._sparse_encoder,
                ).index_version(
                    workspace_id=context.workspace_id,
                    document_version_id=context.document_version_id,
                )
        except (EntityNotFoundError, InvalidRetrievalVectorError, ValueError) as error:
            raise PermanentIngestionError(str(error)) from error
        except Exception as error:
            raise RetrievalIndexingError("retrieval index is temporarily unavailable") from error
