"""TC-5.3 and TC-5.6 through TC-5.9 staged worker behavior tests."""

from __future__ import annotations

from collections.abc import Iterator
from sqlite3 import Connection as SQLiteConnection

import pytest
from sqlalchemy import Engine, create_engine, event

from packages.domain import (
    Base,
    Document,
    DocumentStatus,
    DocumentVersion,
    IngestionJob,
    IngestionJobStatus,
    IngestionStage,
    UploadStatus,
)
from packages.ingestion import (
    IngestionJobService,
    IngestionPipeline,
    InMemoryJobQueue,
    PermanentIngestionError,
    StageContext,
    TransientIngestionError,
)
from packages.storage import (
    InMemoryObjectStorage,
    UploadService,
    create_session_factory,
    session_scope,
)
from packages.storage.repositories import UserRepository, WorkspaceRepository

PDF = b"%PDF-1.7\nworker source"


@pytest.fixture
def database_engine() -> Iterator[Engine]:
    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection: SQLiteConnection, _record: object) -> None:
        connection.create_function("char_length", 1, len)
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def seed_job(engine: Engine, *, max_retries: int = 2) -> tuple[object, object, object]:
    factory = create_session_factory(engine)
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test-key")
    queue = InMemoryJobQueue()
    with session_scope(factory) as session:
        user = UserRepository(session).create(email="worker@example.com", display_name="Worker")
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id, name="Worker"
        )
        uploaded = UploadService(session, storage, max_bytes=1024).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="Source",
            original_filename="source.pdf",
            declared_content_type="application/pdf",
            data=PDF,
        )
    submitted = IngestionJobService(factory, queue, max_retries=max_retries).submit(
        workspace_id=workspace.id,
        document_version_id=uploaded.version.id,
        requested_by_user_id=user.id,
    )
    return workspace, submitted, queue


def test_worker_progresses_all_stages_and_completes(database_engine: Engine) -> None:
    _workspace, submitted, _queue = seed_job(database_engine)
    factory = create_session_factory(database_engine)
    observed: list[tuple[IngestionStage, int, int]] = []

    def handler(stage: IngestionStage):
        def record(context: StageContext) -> None:
            with session_scope(factory) as session:
                job = session.get(IngestionJob, context.job_id)
                assert job is not None
                observed.append((job.stage, context.attempt_number, job.progress_percent))

        return record

    handlers = {
        stage: handler(stage)
        for stage in (
            IngestionStage.VALIDATING,
            IngestionStage.PARSING,
            IngestionStage.EXTRACTING,
            IngestionStage.CHUNKING,
            IngestionStage.EMBEDDING,
            IngestionStage.INDEXING,
        )
    }

    outcome = IngestionPipeline(factory, handlers).run(submitted.job_id)

    assert [stage for stage, _attempt, _progress in observed] == list(handlers)
    assert [progress for _stage, _attempt, progress in observed] == [10, 25, 40, 60, 75, 90]
    assert {attempt for _stage, attempt, _progress in observed} == {1}
    assert outcome.status is IngestionJobStatus.COMPLETED
    assert outcome.stage is IngestionStage.COMPLETED
    assert outcome.progress_percent == 100
    with session_scope(factory) as session:
        job = session.get(IngestionJob, submitted.job_id)
        assert job is not None
        document = session.get(Document, job.document_id)
        version = session.get(DocumentVersion, job.document_version_id)
        assert document is not None and document.status is DocumentStatus.READY
        assert version is not None and version.upload_status is UploadStatus.READY


def test_duplicate_delivery_after_completion_is_a_no_op(database_engine: Engine) -> None:
    _workspace, submitted, _queue = seed_job(database_engine)
    factory = create_session_factory(database_engine)
    calls: list[IngestionStage] = []

    def record(context: StageContext) -> None:
        del context
        calls.append(IngestionStage.VALIDATING)

    pipeline = IngestionPipeline(factory, {IngestionStage.VALIDATING: record})
    first = pipeline.run(submitted.job_id)
    second = pipeline.run(submitted.job_id)

    assert first == second
    assert calls == [IngestionStage.VALIDATING]
    assert second.attempt_count == 1


def test_transient_failure_retries_from_failed_stage_within_limit(
    database_engine: Engine,
) -> None:
    _workspace, submitted, _queue = seed_job(database_engine, max_retries=2)
    factory = create_session_factory(database_engine)
    embedding_calls = 0

    def embed(_context: StageContext) -> None:
        nonlocal embedding_calls
        embedding_calls += 1
        if embedding_calls == 1:
            raise TransientIngestionError("embedding service timed out")

    pipeline = IngestionPipeline(factory, {IngestionStage.EMBEDDING: embed})

    with pytest.raises(TransientIngestionError):
        pipeline.run(submitted.job_id)
    outcome = pipeline.run(submitted.job_id)

    assert embedding_calls == 2
    assert outcome.status is IngestionJobStatus.COMPLETED
    assert outcome.attempt_count == 2


def test_transient_failure_stops_at_durable_retry_limit(database_engine: Engine) -> None:
    _workspace, submitted, _queue = seed_job(database_engine, max_retries=0)
    factory = create_session_factory(database_engine)

    def embed(_context: StageContext) -> None:
        raise TransientIngestionError("embedding service timed out")

    outcome = IngestionPipeline(factory, {IngestionStage.EMBEDDING: embed}).run(submitted.job_id)

    assert outcome.status is IngestionJobStatus.FAILED
    assert outcome.stage is IngestionStage.FAILED
    assert outcome.attempt_count == 1
    with session_scope(factory) as session:
        job = session.get(IngestionJob, submitted.job_id)
        assert job is not None
        assert job.failure_code == "retry_exhausted"
        assert job.last_error == "embedding service timed out"


def test_permanent_parse_failure_records_useful_error_without_retry(
    database_engine: Engine,
) -> None:
    _workspace, submitted, _queue = seed_job(database_engine)
    factory = create_session_factory(database_engine)
    parse_calls = 0

    def parse(_context: StageContext) -> None:
        nonlocal parse_calls
        parse_calls += 1
        raise PermanentIngestionError("corrupted PDF structure")

    pipeline = IngestionPipeline(factory, {IngestionStage.PARSING: parse})
    outcome = pipeline.run(submitted.job_id)
    duplicate = pipeline.run(submitted.job_id)

    assert outcome.status is IngestionJobStatus.FAILED
    assert duplicate == outcome
    assert parse_calls == 1
    with session_scope(factory) as session:
        job = session.get(IngestionJob, submitted.job_id)
        assert job is not None
        assert job.failure_code == "permanent_failure"
        assert job.last_error == "corrupted PDF structure"
        document = session.get(Document, job.document_id)
        version = session.get(DocumentVersion, job.document_version_id)
        assert document is not None and document.status is DocumentStatus.FAILED
        assert version is not None and version.upload_status is UploadStatus.FAILED


def test_active_cancellation_stops_before_next_stage(database_engine: Engine) -> None:
    workspace, submitted, queue = seed_job(database_engine)
    factory = create_session_factory(database_engine)
    stages: list[IngestionStage] = []

    def cancel_during_validation(_context: StageContext) -> None:
        stages.append(IngestionStage.VALIDATING)
        IngestionJobService(factory, queue, max_retries=2).cancel(
            workspace_id=workspace.id,
            job_id=submitted.job_id,
        )

    pipeline = IngestionPipeline(
        factory,
        {
            IngestionStage.VALIDATING: cancel_during_validation,
            IngestionStage.PARSING: lambda _context: stages.append(IngestionStage.PARSING),
        },
    )

    outcome = pipeline.run(submitted.job_id)

    assert stages == [IngestionStage.VALIDATING]
    assert outcome.status is IngestionJobStatus.CANCELLED
    assert outcome.stage is IngestionStage.CANCELLED
