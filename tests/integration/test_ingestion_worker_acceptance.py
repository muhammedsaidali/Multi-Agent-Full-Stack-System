"""Live Redis and PostgreSQL acceptance for Phase 05 worker recovery."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

import pytest
from redis import Redis
from reportlab.pdfgen import canvas
from sqlalchemy import Engine

from packages.config import (
    load_ingestion_settings,
    load_object_storage_settings,
    load_persistence_settings,
)
from packages.domain import IngestionJob, IngestionJobStatus, IngestionStage
from packages.ingestion import CeleryJobQueue, IngestionJobService, QueueHealth, create_celery_app
from packages.storage import (
    UploadService,
    create_database_engine,
    create_minio_storage,
    create_session_factory,
    session_scope,
)
from packages.storage.repositories import UserRepository, WorkspaceRepository

if os.getenv("RUN_POSTGRES_TESTS") != "1" or os.getenv("RUN_INGESTION_TESTS") != "1":
    pytest.skip(
        "set RUN_POSTGRES_TESTS=1 and RUN_INGESTION_TESTS=1 for destructive live tests",
        allow_module_level=True,
    )

pytestmark = [pytest.mark.integration, pytest.mark.slow]
ROOT = Path(__file__).resolve().parents[2]


def make_pdf() -> bytes:
    output = io.BytesIO()
    document = canvas.Canvas(output)
    document.drawString(
        72,
        720,
        "Live ingestion worker acceptance contains enough native text for Phase 06.",
    )
    document.save()
    return output.getvalue()


PDF = make_pdf()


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
def queue() -> Iterator[CeleryJobQueue]:
    settings = load_ingestion_settings(env_file=None)
    redis = Redis.from_url(str(settings.redis_url))
    redis.flushdb()
    app = create_celery_app(settings)
    queue = CeleryJobQueue(
        app,
        queue_name=settings.ingestion_queue_name,
        max_publish_retries=settings.ingestion_max_retries,
        health_timeout_seconds=settings.ingestion_worker_health_timeout_seconds,
    )
    yield queue
    app.close()
    redis.flushdb()
    redis.close()


@contextmanager
def running_worker(queue: CeleryJobQueue) -> Iterator[QueueHealth]:
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "celery",
            "-A",
            "apps.worker.main:celery_app",
            "worker",
            "--pool=solo",
            "--concurrency=1",
            "--loglevel=WARNING",
            "--hostname=phase05@%h",
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    try:
        health = wait_for_worker_health(queue, expected=True)
        yield health
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        wait_for_worker_health(queue, expected=False)


def wait_for_worker_health(
    queue: CeleryJobQueue,
    *,
    expected: bool,
    timeout: float = 30,
) -> QueueHealth:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        health = queue.health()
        if health.healthy is expected:
            return health
        time.sleep(0.2)
    state = "healthy" if expected else "stopped"
    raise AssertionError(f"worker did not become {state}")


def wait_until(predicate: Callable[[], bool], *, message: str, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.2)
    raise AssertionError(message)


def seed_uploaded_version(engine: Engine, suffix: str) -> tuple[UUID, UUID, UUID]:
    factory = create_session_factory(engine)
    storage = create_minio_storage(load_object_storage_settings(env_file=None))
    storage.ensure_bucket()
    with session_scope(factory) as session:
        user = UserRepository(session).create(
            email=f"phase05-{suffix}@example.test", display_name="Phase 05"
        )
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id, name=f"Phase 05 {suffix}"
        )
        uploaded = UploadService(session, storage, max_bytes=100_000).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="Worker source",
            original_filename=f"{suffix}.pdf",
            declared_content_type="application/pdf",
            data=PDF,
        )
        return user.id, workspace.id, uploaded.version.id


def read_job(engine: Engine, job_id: UUID) -> IngestionJob:
    with session_scope(create_session_factory(engine)) as session:
        job = session.get(IngestionJob, job_id)
        assert job is not None
        session.expunge(job)
        return job


def test_queued_job_survives_worker_restart_and_duplicate_delivery(
    postgres_engine: Engine,
    queue: CeleryJobQueue,
) -> None:
    """TC-5.1-5.6: submission stays responsive and recovery is idempotent."""

    with running_worker(queue) as health:
        assert health.healthy
        assert health.worker_names

    user_id, workspace_id, version_id = seed_uploaded_version(postgres_engine, "recovery")
    service = IngestionJobService(
        create_session_factory(postgres_engine),
        queue,
        max_retries=load_ingestion_settings(env_file=None).ingestion_max_retries,
    )
    started = time.monotonic()
    submitted = service.submit(
        workspace_id=workspace_id,
        document_version_id=version_id,
        requested_by_user_id=user_id,
    )
    elapsed = time.monotonic() - started

    assert submitted.enqueued
    assert elapsed < 2
    queued = read_job(postgres_engine, submitted.job_id)
    assert queued.status is IngestionJobStatus.QUEUED
    assert queued.stage is IngestionStage.QUEUED
    assert queued.attempt_count == 0

    with running_worker(queue):
        wait_until(
            lambda: (
                read_job(postgres_engine, submitted.job_id).status is IngestionJobStatus.COMPLETED
            ),
            message="restarted worker did not complete queued job",
        )
        completed = read_job(postgres_engine, submitted.job_id)
        assert completed.stage is IngestionStage.COMPLETED
        assert completed.progress_percent == 100
        assert completed.attempt_count == 1

        queue.enqueue(submitted.job_id)
        redis = Redis.from_url(str(load_ingestion_settings(env_file=None).redis_url))
        try:
            wait_until(
                lambda: redis.llen(load_ingestion_settings(env_file=None).ingestion_queue_name)
                == 0,
                message="duplicate delivery was not consumed",
            )
        finally:
            redis.close()
        assert read_job(postgres_engine, submitted.job_id).attempt_count == 1


def test_queued_cancellation_remains_authoritative_after_worker_recovery(
    postgres_engine: Engine,
    queue: CeleryJobQueue,
) -> None:
    """TC-5.9: a cancelled queued job cannot start after worker recovery."""

    user_id, workspace_id, version_id = seed_uploaded_version(postgres_engine, "cancel")
    service = IngestionJobService(
        create_session_factory(postgres_engine),
        queue,
        max_retries=load_ingestion_settings(env_file=None).ingestion_max_retries,
    )
    submitted = service.submit(
        workspace_id=workspace_id,
        document_version_id=version_id,
        requested_by_user_id=user_id,
    )
    cancelled = service.cancel(workspace_id=workspace_id, job_id=submitted.job_id)

    assert cancelled.cancelled
    with running_worker(queue):
        time.sleep(1)
    job = read_job(postgres_engine, submitted.job_id)
    assert job.status is IngestionJobStatus.CANCELLED
    assert job.stage is IngestionStage.CANCELLED
    assert job.attempt_count == 0
