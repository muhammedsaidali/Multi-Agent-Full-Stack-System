"""Phase 08 retrieval-indexing worker-stage failure routing tests."""

from __future__ import annotations

from collections.abc import Iterator
from sqlite3 import Connection as SQLiteConnection
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event

from packages.domain import Base, IngestionStage
from packages.ingestion import (
    PermanentIngestionError,
    RetrievalIndexingError,
    RetrievalIndexingStageHandlers,
    StageContext,
)
from packages.retrieval import EvidenceIndexingService, SparseVectorValues
from packages.storage import create_session_factory


class UnusedStore:
    def ensure_collection(self) -> None:
        raise AssertionError("patched indexer must run")

    def delete_document_version(self, **_kwargs: object) -> None:
        raise AssertionError("patched indexer must run")

    def upsert(self, *_args: object, **_kwargs: object) -> None:
        raise AssertionError("patched indexer must run")


class UnusedDenseEncoder:
    model_version = "unused"

    def embed(self, _text: str) -> list[float]:
        raise AssertionError("patched indexer must run")


class UnusedSparseEncoder:
    model_version = "unused"

    def embed(self, _text: str) -> SparseVectorValues:
        raise AssertionError("patched indexer must run")


@pytest.fixture
def handlers() -> Iterator[RetrievalIndexingStageHandlers]:
    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection: SQLiteConnection, _record: object) -> None:
        connection.create_function("char_length", 1, len)

    Base.metadata.create_all(engine)
    yield RetrievalIndexingStageHandlers(
        create_session_factory(engine),
        UnusedStore(),
        dense_encoder=UnusedDenseEncoder(),
        sparse_encoder=UnusedSparseEncoder(),
    )
    engine.dispose()


@pytest.fixture
def context() -> StageContext:
    return StageContext(
        job_id=uuid4(),
        workspace_id=uuid4(),
        document_id=uuid4(),
        document_version_id=uuid4(),
        attempt_number=1,
    )


def test_indexing_handler_is_registered_for_the_indexing_stage(
    handlers: RetrievalIndexingStageHandlers,
) -> None:
    assert handlers.as_mapping() == {IngestionStage.INDEXING: handlers.index}


def test_invalid_index_data_is_a_permanent_failure(
    monkeypatch: pytest.MonkeyPatch,
    handlers: RetrievalIndexingStageHandlers,
    context: StageContext,
) -> None:
    def fail_index(*_args: object, **_kwargs: object) -> None:
        raise ValueError("vector dimensions do not match")

    monkeypatch.setattr(EvidenceIndexingService, "index_version", fail_index)

    with pytest.raises(PermanentIngestionError, match="vector dimensions"):
        handlers.index(context)


def test_qdrant_outage_is_a_retryable_failure(
    monkeypatch: pytest.MonkeyPatch,
    handlers: RetrievalIndexingStageHandlers,
    context: StageContext,
) -> None:
    def fail_index(*_args: object, **_kwargs: object) -> None:
        raise ConnectionError("Qdrant unavailable")

    monkeypatch.setattr(EvidenceIndexingService, "index_version", fail_index)

    with pytest.raises(RetrievalIndexingError, match="temporarily unavailable"):
        handlers.index(context)
