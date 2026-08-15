"""Transactional upload, deduplication, and failure-consistency tests."""

from collections.abc import Iterator
from sqlite3 import Connection as SQLiteConnection

import pytest
from sqlalchemy import Engine, create_engine, event, func, select

from packages.domain import Base, Document, DocumentVersion, UploadStatus
from packages.storage import (
    InMemoryObjectStorage,
    ObjectStorageError,
    UploadService,
    create_session_factory,
    session_scope,
)
from packages.storage.repositories import UserRepository, WorkspaceRepository

PDF = b"%PDF-1.7\ncontent"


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


def seed(session: object) -> tuple[object, object]:
    user = UserRepository(session).create(email="owner@example.com", display_name="Owner")  # type: ignore[arg-type]
    workspace = WorkspaceRepository(session).create_with_owner(  # type: ignore[arg-type]
        owner_user_id=user.id, name="Uploads"
    )
    return user, workspace


def test_valid_upload_persists_hash_key_and_uploaded_state(database_engine: Engine) -> None:
    factory = create_session_factory(database_engine)
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"key")
    with session_scope(factory) as session:
        user, workspace = seed(session)
        result = UploadService(session, storage, max_bytes=1024).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="Report",
            original_filename="report.pdf",
            declared_content_type="application/pdf",
            data=PDF,
        )
        assert result.uploaded is True
        assert result.version.upload_status is UploadStatus.UPLOADED
        assert result.version.object_key is not None
        assert storage.download(result.version.object_key) == PDF


def test_duplicate_content_creates_no_second_version(database_engine: Engine) -> None:
    factory = create_session_factory(database_engine)
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"key")
    with session_scope(factory) as session:
        user, workspace = seed(session)
        service = UploadService(session, storage, max_bytes=1024)
        first = service.upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="First",
            original_filename="one.pdf",
            declared_content_type="application/pdf",
            data=PDF,
        )
        second = service.upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="Second",
            original_filename="two.pdf",
            declared_content_type="application/pdf",
            data=PDF,
        )
        assert second.created is False
        assert second.version.id == first.version.id
        assert session.scalar(select(func.count()).select_from(DocumentVersion)) == 1
        assert session.scalar(select(func.count()).select_from(Document)) == 1


class FailingStorage(InMemoryObjectStorage):
    def upload(self, *, key: str, data: bytes, content_type: str):  # type: ignore[no-untyped-def]
        raise ObjectStorageError("unavailable")


def test_storage_failure_persists_failed_never_uploaded(database_engine: Engine) -> None:
    factory = create_session_factory(database_engine)
    storage = FailingStorage(bucket="tests", signing_key=b"key")
    with session_scope(factory) as session:
        user, workspace = seed(session)
        result = UploadService(session, storage, max_bytes=1024).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="Failed",
            original_filename="failed.pdf",
            declared_content_type="application/pdf",
            data=PDF,
        )
        assert result.uploaded is False
        assert result.version.upload_status is UploadStatus.FAILED
        assert storage.exists(result.version.object_key or "missing") is False
