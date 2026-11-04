"""Measure isolated 50-document Celery ingestion and worker restart.

This uses synthetic one-page PDFs, a dedicated ``*_test`` PostgreSQL database,
and an otherwise empty non-default Redis database. It does not benchmark model
inference, OCR, vector indexing, or real-document complexity.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from redis import Redis
from reportlab.pdfgen import canvas  # type: ignore[import-untyped]
from sqlalchemy import select

from packages.config import (
    load_ingestion_settings,
    load_object_storage_settings,
    load_persistence_settings,
)
from packages.domain import IngestionJob, IngestionJobStatus
from packages.ingestion import CeleryJobQueue, IngestionJobService, create_celery_app
from packages.storage import (
    SessionFactory,
    UploadService,
    create_database_engine,
    create_minio_storage,
    create_session_factory,
    session_scope,
)
from packages.storage.repositories import UserRepository, WorkspaceRepository


def _pdf(index: int) -> bytes:
    output = io.BytesIO()
    document = canvas.Canvas(output)
    document.drawString(72, 720, f"Benchmark document {index:02d}: synthetic recovery evidence.")
    document.save()
    return output.getvalue()


def _start_worker() -> subprocess.Popen[bytes]:
    return subprocess.Popen(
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
            "--hostname=benchmark-v2@%h",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )


def _wait_for_worker(queue: CeleryJobQueue, timeout: float = 45) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if queue.health().healthy:
            return
        time.sleep(0.25)
    raise TimeoutError("isolated benchmark worker did not become healthy")


def _snapshot(factory: SessionFactory, workspace_id: UUID) -> list[IngestionJob]:
    with session_scope(factory) as session:
        jobs = list(
            session.scalars(
                select(IngestionJob).where(IngestionJob.workspace_id == workspace_id)
            )
        )
        for job in jobs:
            session.expunge(job)
        return jobs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--documents", type=int, default=50)
    parser.add_argument("--crash-after-completed", type=int, default=5)
    parser.add_argument("--automatic-recovery-grace-seconds", type=int, default=60)
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.crash_after_completed < args.documents <= 100:
        raise ValueError("require 1 <= crash-after-completed < documents <= 100")
    if os.getenv("MULTIMODAL_PROCESSING_ENABLED") != "false" or os.getenv(
        "RETRIEVAL_INDEXING_ENABLED"
    ) != "false":
        raise ValueError("disable optional multimodal processing and indexing for this test")
    database = load_persistence_settings(env_file=None)
    ingestion = load_ingestion_settings(env_file=None)
    storage_settings = load_object_storage_settings(env_file=None)
    if not str(database.database_url).rsplit("/", 1)[-1].endswith("_test"):
        raise ValueError("DATABASE_URL must target a dedicated *_test database")
    if not ingestion.ingestion_queue_name.startswith("benchmark_"):
        raise ValueError("queue name must start with benchmark_")
    if int(str(ingestion.redis_url).rsplit("/", 1)[-1]) == 0:
        raise ValueError("Redis database 0 is reserved for the application")
    if args.output.exists():
        raise FileExistsError(args.output)
    redis = Redis.from_url(str(ingestion.redis_url))
    if redis.dbsize() != 0:
        raise RuntimeError("isolated Redis database is not empty; refusing to flush it")
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
    engine = create_database_engine(database)
    factory = create_session_factory(engine)
    storage = create_minio_storage(storage_settings)
    storage.ensure_bucket()
    app = create_celery_app(ingestion)
    queue = CeleryJobQueue(
        app,
        queue_name=ingestion.ingestion_queue_name,
        max_publish_retries=ingestion.ingestion_max_retries,
        health_timeout_seconds=ingestion.ingestion_worker_health_timeout_seconds,
    )
    service = IngestionJobService(factory, queue, max_retries=ingestion.ingestion_max_retries)
    worker: subprocess.Popen[bytes] | None = None
    workspace_id: UUID | None = None
    started = time.monotonic()
    crash_seconds: float | None = None
    recovery_seconds: float | None = None
    recovered_publications = 0
    manually_republished_running = 0
    completed_before_manual_recovery: int | None = None
    try:
        with session_scope(factory) as session:
            user = UserRepository(session).create(
                email=f"benchmark-v2-{uuid4().hex}@example.test",
                display_name="Benchmark v2 worker recovery",
            )
            workspace = WorkspaceRepository(session).create_with_owner(
                owner_user_id=user.id, name="Benchmark v2 worker recovery"
            )
            user_id, workspace_id = user.id, workspace.id
        for index in range(args.documents):
            with session_scope(factory) as session:
                uploaded = UploadService(session, storage, max_bytes=100_000).upload_document(
                    workspace_id=workspace_id,
                    user_id=user_id,
                    title=f"Synthetic recovery {index:02d}",
                    original_filename=f"recovery-{index:02d}.pdf",
                    declared_content_type="application/pdf",
                    data=_pdf(index),
                )
                version_id = uploaded.version.id
            submitted = service.submit(
                workspace_id=workspace_id,
                document_version_id=version_id,
                requested_by_user_id=user_id,
            )
            if not submitted.enqueued:
                raise RuntimeError(f"document {index} was not queued")
        submission_seconds = time.monotonic() - started
        print(f"QUEUED={args.documents} SUBMISSION_SECONDS={submission_seconds:.1f}", flush=True)
        worker = _start_worker()
        _wait_for_worker(queue)
        deadline = time.monotonic() + args.timeout_seconds
        while time.monotonic() < deadline:
            jobs = _snapshot(factory, workspace_id)
            completed = sum(job.status is IngestionJobStatus.COMPLETED for job in jobs)
            running = sum(job.status is IngestionJobStatus.RUNNING for job in jobs)
            if completed >= args.crash_after_completed and running >= 1:
                break
            time.sleep(0.1)
        else:
            raise TimeoutError("worker did not reach the crash checkpoint")
        crash_seconds = time.monotonic() - started
        print(f"CRASH_AT_SECONDS={crash_seconds:.1f} COMPLETED_BEFORE_CRASH={completed}", flush=True)
        worker.kill()
        worker.wait(timeout=15)
        worker = None
        recovered_publications = service.recover_queued(limit=args.documents)
        worker = _start_worker()
        _wait_for_worker(queue)
        restarted = time.monotonic()
        while time.monotonic() < deadline:
            jobs = _snapshot(factory, workspace_id)
            if len(jobs) == args.documents and all(
                job.status in {IngestionJobStatus.COMPLETED, IngestionJobStatus.FAILED}
                for job in jobs
            ):
                break
            if (
                completed_before_manual_recovery is None
                and time.monotonic() - restarted >= args.automatic_recovery_grace_seconds
            ):
                completed_before_manual_recovery = sum(
                    job.status is IngestionJobStatus.COMPLETED for job in jobs
                )
                active = app.control.inspect(timeout=1).active() or {}
                active_ids = {
                    task["id"]
                    for worker_tasks in active.values()
                    for task in worker_tasks
                    if isinstance(task, dict) and isinstance(task.get("id"), str)
                }
                stale = [
                    job
                    for job in jobs
                    if job.status is IngestionJobStatus.RUNNING and str(job.id) not in active_ids
                ]
                for job in stale:
                    queue.enqueue(job.id)
                manually_republished_running = len(stale)
                print(
                    f"AUTO_RECOVERY_GRACE_SECONDS={args.automatic_recovery_grace_seconds} "
                    f"COMPLETED={completed_before_manual_recovery} "
                    f"MANUALLY_REPUBLISHED_RUNNING={manually_republished_running}",
                    flush=True,
                )
            time.sleep(0.5)
        recovery_seconds = time.monotonic() - restarted
        jobs = _snapshot(factory, workspace_id)
        completed_jobs = [job for job in jobs if job.status is IngestionJobStatus.COMPLETED]
        if completed_jobs:
            first = completed_jobs[0]
            attempts_before = first.attempt_count
            queue.enqueue(first.id)
            time.sleep(2)
            duplicate_attempt_delta = next(
                job.attempt_count - attempts_before
                for job in _snapshot(factory, workspace_id)
                if job.id == first.id
            )
        else:
            duplicate_attempt_delta = None
        statuses = Counter(job.status.value for job in jobs)
        result = {
            "run_utc": datetime.now(UTC).isoformat(),
            "status": "complete" if statuses.get("completed", 0) == args.documents else "incomplete",
            "scope": "synthetic_one_page_pdfs_core_ingestion_only",
            "document_count": args.documents,
            "completed": statuses.get("completed", 0),
            "failed": statuses.get("failed", 0),
            "queued": statuses.get("queued", 0),
            "running": statuses.get("running", 0),
            "attempts_gt_one": sum(job.attempt_count > 1 for job in jobs),
            "max_attempts_observed": max((job.attempt_count for job in jobs), default=0),
            "duplicate_delivery_attempt_delta": duplicate_attempt_delta,
            "republished_queued_jobs": recovered_publications,
            "automatic_recovery_grace_seconds": args.automatic_recovery_grace_seconds,
            "completed_before_manual_recovery": completed_before_manual_recovery,
            "manually_republished_running": manually_republished_running,
            "submission_seconds": round(submission_seconds, 3),
            "crash_at_seconds": round(crash_seconds, 3),
            "post_restart_seconds": round(recovery_seconds, 3),
            "total_seconds": round(time.monotonic() - started, 3),
            "workspace_id": str(workspace_id),
            "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        }
        with args.output.open("x", encoding="utf-8") as output:
            json.dump(result, output, indent=2, sort_keys=True)
            output.write("\n")
        print(json.dumps(result, sort_keys=True), flush=True)
        if result["status"] != "complete" or duplicate_attempt_delta != 0:
            raise SystemExit(1)
    finally:
        if worker is not None:
            worker.terminate()
            try:
                worker.wait(timeout=15)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait(timeout=5)
        app.close()
        engine.dispose()
        redis.close()


if __name__ == "__main__":
    main()
