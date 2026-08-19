"""Celery task wrapper for the durable ingestion pipeline."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from celery import Task

from apps.worker.celery_app import celery_app
from apps.worker.runtime import get_ingestion_pipeline
from packages.config import load_ingestion_settings
from packages.ingestion.celery_queue import INGESTION_TASK_NAME
from packages.ingestion.errors import TransientIngestionError

settings = load_ingestion_settings()


@celery_app.task(
    bind=True,
    name=INGESTION_TASK_NAME,
    acks_late=True,
    reject_on_worker_lost=True,
    max_retries=settings.ingestion_max_retries,
)
def process_ingestion_job(task: Task[Any, Any], job_id: str) -> dict[str, object]:
    """Execute one durable job and schedule only controlled transient retries."""

    try:
        outcome = get_ingestion_pipeline().run(UUID(job_id))
    except TransientIngestionError as error:
        delay = settings.ingestion_retry_backoff_seconds * (2**task.request.retries)
        raise task.retry(
            exc=error,
            countdown=min(delay, 3600),
            max_retries=settings.ingestion_max_retries,
        ) from error
    return {
        "job_id": str(outcome.job_id),
        "status": outcome.status.value,
        "stage": outcome.stage.value,
        "attempt_count": outcome.attempt_count,
    }
