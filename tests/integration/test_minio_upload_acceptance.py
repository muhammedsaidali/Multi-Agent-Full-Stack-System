"""Live PostgreSQL and MinIO acceptance tests for Phase 04."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import httpx
import pytest
import urllib3
from minio import Minio
from sqlalchemy import Engine, func, select

from packages.config import load_object_storage_settings, load_persistence_settings
from packages.domain import Document, DocumentVersion, UploadStatus
from packages.storage import (
    MinioObjectStorage,
    UploadService,
    create_database_engine,
    create_minio_storage,
    create_session_factory,
    session_scope,
)
from packages.storage.repositories import UserRepository, WorkspaceRepository

if os.getenv("RUN_POSTGRES_TESTS") != "1" or os.getenv("RUN_MINIO_TESTS") != "1":
    pytest.skip(
        "set RUN_POSTGRES_TESTS=1 and RUN_MINIO_TESTS=1 for destructive live tests",
        allow_module_level=True,
    )

pytestmark = [pytest.mark.integration, pytest.mark.slow]
ROOT = Path(__file__).resolve().parents[2]
PDF = b"%PDF-1.7\nlive object storage acceptance"


def run_alembic(*arguments: str) -> None:
    subprocess.run([sys.executable, "-m", "alembic", *arguments], cwd=ROOT, check=True)


@pytest.fixture(scope="module")
def postgres_engine() -> Iterator[Engine]:
    settings = load_persistence_settings(env_file=None)
    assert str(settings.database_url).rsplit("/", 1)[-1].endswith("_test")
    run_alembic("downgrade", "base")
    run_alembic("upgrade", "head")
    engine = create_database_engine(settings)
    yield engine
    engine.dispose()
    run_alembic("downgrade", "base")


@pytest.fixture(scope="module")
def minio_storage() -> MinioObjectStorage:
    storage = create_minio_storage(load_object_storage_settings(env_file=None))
    storage.ensure_bucket()
    return storage


@pytest.fixture(scope="module")
def owner_workspace(postgres_engine: Engine) -> tuple[UUID, UUID]:
    factory = create_session_factory(postgres_engine)
    with session_scope(factory) as session:
        user = UserRepository(session).create(
            email="phase04-owner@example.test", display_name="Phase 04 Owner"
        )
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id, name="Phase 04"
        )
        return user.id, workspace.id


def test_live_upload_deduplication_download_and_signed_url_expiry(
    postgres_engine: Engine,
    minio_storage: MinioObjectStorage,
    owner_workspace: tuple[UUID, UUID],
) -> None:
    """TC-4.1, 4.5-4.8: persist safe distinct objects and enforce URL expiry."""

    user_id, workspace_id = owner_workspace
    factory = create_session_factory(postgres_engine)
    keys: list[str] = []
    with session_scope(factory) as session:
        service = UploadService(session, minio_storage, max_bytes=1024)
        first = service.upload_document(
            workspace_id=workspace_id,
            user_id=user_id,
            title="First",
            original_filename="../../report.pdf",
            declared_content_type="application/pdf",
            data=PDF,
        )
        duplicate = service.upload_document(
            workspace_id=workspace_id,
            user_id=user_id,
            title="Duplicate",
            original_filename="another-name.pdf",
            declared_content_type="application/pdf",
            data=PDF,
        )
        distinct = service.upload_document(
            workspace_id=workspace_id,
            user_id=user_id,
            title="Distinct",
            original_filename="report.pdf",
            declared_content_type="application/pdf",
            data=PDF + b" changed",
        )
        assert first.uploaded and distinct.uploaded
        assert duplicate.created is False
        assert duplicate.version.id == first.version.id
        assert first.version.original_filename == "report.pdf"
        assert first.version.object_key is not None
        assert distinct.version.object_key is not None
        assert "report" not in first.version.object_key
        assert ".." not in first.version.object_key
        assert first.version.object_key != distinct.version.object_key
        keys = [first.version.object_key, distinct.version.object_key]

    try:
        with session_scope(factory) as session:
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(Document)
                    .where(Document.workspace_id == workspace_id)
                )
                == 2
            )
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(DocumentVersion)
                    .where(DocumentVersion.workspace_id == workspace_id)
                )
                == 2
            )
        assert minio_storage.download(keys[0]) == PDF
        signed = minio_storage.create_signed_url(keys[0], expires_in=timedelta(seconds=1))
        with httpx.Client(trust_env=False) as client:
            before_expiry = client.get(signed.url)
            assert before_expiry.status_code == 200
            assert before_expiry.content == PDF
            time.sleep(2)
            after_expiry = client.get(signed.url)
            assert after_expiry.status_code == 403
    finally:
        for key in keys:
            minio_storage.delete(key)


def test_minio_unavailable_never_persists_uploaded_state(
    postgres_engine: Engine,
    owner_workspace: tuple[UUID, UUID],
) -> None:
    """TC-4.9: provider failure commits an explicit failed state, never uploaded."""

    user_id, workspace_id = owner_workspace
    pool = urllib3.PoolManager(
        timeout=urllib3.Timeout(connect=0.2, read=0.2),
        retries=False,
    )
    unavailable = MinioObjectStorage(
        Minio(
            "127.0.0.1:1",
            access_key="unavailable",
            secret_key="unavailable-secret",
            secure=False,
            http_client=pool,
        ),
        bucket="unavailable",
    )
    factory = create_session_factory(postgres_engine)
    with session_scope(factory) as session:
        result = UploadService(session, unavailable, max_bytes=1024).upload_document(
            workspace_id=workspace_id,
            user_id=user_id,
            title="Unavailable",
            original_filename="unavailable.pdf",
            declared_content_type="application/pdf",
            data=PDF + b" unavailable",
        )
        version_id = result.version.id
        assert result.uploaded is False
        assert result.version.upload_status is UploadStatus.FAILED

    with session_scope(factory) as session:
        persisted = session.get(DocumentVersion, version_id)
        assert persisted is not None
        assert persisted.upload_status is UploadStatus.FAILED
