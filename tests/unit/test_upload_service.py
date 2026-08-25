"""Transactional upload, deduplication, and failure-consistency tests."""

from collections.abc import Iterator
from sqlite3 import Connection as SQLiteConnection

import pytest
from sqlalchemy import Engine, create_engine, event, func, select

from packages.domain import Base, Document, DocumentVersion, UploadStatus
from packages.storage import (
    FileSignatureMismatchError,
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


class RecordingStorage(InMemoryObjectStorage):
    def __init__(self) -> None:
        super().__init__(bucket="tests", signing_key=b"key")
        self.upload_calls = 0

    def upload(self, *, key: str, data: bytes, content_type: str):  # type: ignore[no-untyped-def]
        self.upload_calls += 1
        return super().upload(key=key, data=data, content_type=content_type)


def test_disguised_executable_is_rejected_before_storage(database_engine: Engine) -> None:
    """TC-14.6: extension and MIME claims cannot bypass magic-byte validation."""

    factory = create_session_factory(database_engine)
    storage = RecordingStorage()
    with session_scope(factory) as session:
        user, workspace = seed(session)
        with pytest.raises(FileSignatureMismatchError):
            UploadService(session, storage, max_bytes=1024).upload_document(
                workspace_id=workspace.id,
                user_id=user.id,
                title="Disguised executable",
                original_filename="malware.pdf",
                declared_content_type="application/pdf",
                data=b"MZ\x90\x00executable",
            )

        assert storage.upload_calls == 0
        assert session.scalar(select(func.count()).select_from(Document)) == 0
        assert session.scalar(select(func.count()).select_from(DocumentVersion)) == 0


def test_traversal_filename_cannot_influence_tenant_object_key(
    database_engine: Engine,
) -> None:
    """TC-14.7: only server-generated, tenant-scoped keys reach storage."""

    factory = create_session_factory(database_engine)
    storage = RecordingStorage()
    with session_scope(factory) as session:
        user, workspace = seed(session)
        result = UploadService(session, storage, max_bytes=1024).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="Traversal attempt",
            original_filename="../../tenant-b/document.pdf",
            declared_content_type="application/pdf",
            data=PDF,
        )

        key = result.version.object_key
        assert key is not None
        assert result.version.original_filename == "document.pdf"
        assert key.startswith(f"workspaces/{workspace.id}/documents/{result.document.id}/")
        assert "tenant-b" not in key
        assert ".." not in key
        assert storage.upload_calls == 1
        assert storage.exists(key)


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
