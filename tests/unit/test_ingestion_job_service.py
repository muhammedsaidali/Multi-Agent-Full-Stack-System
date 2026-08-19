"""TC-5.1, 5.2, 5.4, 5.5, and 5.9 durable job service tests."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from sqlite3 import Connection as SQLiteConnection

import pytest
from sqlalchemy import Engine, create_engine, event, func, select

from packages.domain import Base, IngestionJob, IngestionJobStatus, IngestionStage
from packages.ingestion import IngestionJobService, InMemoryJobQueue
from packages.storage import (
    InMemoryObjectStorage,
    UploadService,
    create_session_factory,
    session_scope,
)
from packages.storage.repositories import UserRepository, WorkspaceRepository

PDF = b"%PDF-1.7\ningestion source"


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


def seed_uploaded_version(engine: Engine) -> tuple[object, object, object]:
    factory = create_session_factory(engine)
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test-key")
    with session_scope(factory) as session:
        user = UserRepository(session).create(email="owner@example.com", display_name="Owner")
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id, name="Ingestion"
        )
        uploaded = UploadService(session, storage, max_bytes=1024).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="Source",
            original_filename="source.pdf",
            declared_content_type="application/pdf",
            data=PDF,
        )
        return user, workspace, uploaded.version


def test_submission_commits_job_before_non_blocking_queue_publish(database_engine: Engine) -> None:
    user, workspace, version = seed_uploaded_version(database_engine)
    factory = create_session_factory(database_engine)
    queue = InMemoryJobQueue()
    service = IngestionJobService(factory, queue, max_retries=3)

    result = service.submit(
        workspace_id=workspace.id,
        document_version_id=version.id,
        requested_by_user_id=user.id,
    )

    assert result.created and result.enqueued
    assert queue.enqueued == [result.job_id]
    with session_scope(factory) as session:
        job = session.get(IngestionJob, result.job_id)
        assert job is not None
        assert job.status is IngestionJobStatus.QUEUED
        assert job.stage is IngestionStage.QUEUED
        assert job.max_attempts == 4


def test_duplicate_submission_reuses_one_durable_job(database_engine: Engine) -> None:
    user, workspace, version = seed_uploaded_version(database_engine)
    factory = create_session_factory(database_engine)
    queue = InMemoryJobQueue()
    service = IngestionJobService(factory, queue, max_retries=3)

    first = service.submit(
        workspace_id=workspace.id,
        document_version_id=version.id,
        requested_by_user_id=user.id,
    )
    second = service.submit(
        workspace_id=workspace.id,
        document_version_id=version.id,
        requested_by_user_id=user.id,
    )

    assert second.job_id == first.job_id
    assert second.created is False
    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(IngestionJob)) == 1


def test_worker_absence_does_not_block_submission_or_lose_job(database_engine: Engine) -> None:
    user, workspace, version = seed_uploaded_version(database_engine)
    factory = create_session_factory(database_engine)
    queue = InMemoryJobQueue(worker_names=())

    result = IngestionJobService(factory, queue, max_retries=3).submit(
        workspace_id=workspace.id,
        document_version_id=version.id,
        requested_by_user_id=user.id,
    )

    assert result.enqueued is True
    assert queue.health().healthy is False
    with session_scope(factory) as session:
        assert session.get(IngestionJob, result.job_id) is not None


def test_broker_failure_leaves_recoverable_queued_job(database_engine: Engine) -> None:
    user, workspace, version = seed_uploaded_version(database_engine)
    factory = create_session_factory(database_engine)
    queue = InMemoryJobQueue(available=False)
    service = IngestionJobService(factory, queue, max_retries=3)

    submitted = service.submit(
        workspace_id=workspace.id,
        document_version_id=version.id,
        requested_by_user_id=user.id,
    )

    assert submitted.enqueued is False
    queue.available = True
    assert service.recover_queued() == 1
    assert queue.enqueued == [submitted.job_id]


def test_cancellation_is_durable_even_if_queue_signal_fails(database_engine: Engine) -> None:
    user, workspace, version = seed_uploaded_version(database_engine)
    factory = create_session_factory(database_engine)
    queue = InMemoryJobQueue()
    service = IngestionJobService(factory, queue, max_retries=3)
    submitted = service.submit(
        workspace_id=workspace.id,
        document_version_id=version.id,
        requested_by_user_id=user.id,
    )
    queue.available = False
    now = datetime(2026, 8, 19, 12, 0, tzinfo=UTC)

    result = service.cancel(workspace_id=workspace.id, job_id=submitted.job_id, now=now)

    assert result.cancelled is True
    assert result.queue_signalled is False
    with session_scope(factory) as session:
        job = session.get(IngestionJob, submitted.job_id)
        assert job is not None
        assert job.status is IngestionJobStatus.CANCELLED
        assert job.stage is IngestionStage.CANCELLED
        assert job.cancel_requested_at is not None
        assert job.cancel_requested_at.replace(tzinfo=UTC) == now
