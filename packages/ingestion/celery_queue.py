"""Celery/Redis implementation of the ingestion job-queue contract."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from celery import Celery

from packages.config import IngestionSettings
from packages.ingestion.queue import (
    QueuedMessage,
    QueueError,
    QueueHealth,
    QueueUnavailableError,
)

INGESTION_TASK_NAME = "multi_agent.ingestion.process"


class CeleryJobQueue:
    """Submit deterministic task IDs and hide Celery provider failures."""

    def __init__(
        self,
        app: Celery,
        *,
        queue_name: str,
        max_publish_retries: int,
        health_timeout_seconds: float,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._app = app
        self._queue_name = queue_name
        self._max_publish_retries = max_publish_retries
        self._health_timeout_seconds = health_timeout_seconds
        self._clock = clock or (lambda: datetime.now(UTC))

    def enqueue(self, job_id: UUID) -> QueuedMessage:
        message_id = str(job_id)
        try:
            result = self._app.send_task(
                INGESTION_TASK_NAME,
                args=(message_id,),
                task_id=message_id,
                queue=self._queue_name,
                retry=True,
                retry_policy={
                    "max_retries": self._max_publish_retries,
                    "interval_start": 0,
                    "interval_step": 0.2,
                    "interval_max": 0.5,
                },
            )
        except Exception as error:
            raise QueueUnavailableError("job queue submission failed") from error
        return QueuedMessage(job_id=job_id, message_id=result.id, queued_at=self._clock())

    def cancel(self, job_id: UUID) -> None:
        try:
            self._app.control.revoke(str(job_id), terminate=False)
        except Exception as error:
            raise QueueError("job cancellation signal failed") from error

    def health(self) -> QueueHealth:
        try:
            response = self._app.control.inspect(timeout=self._health_timeout_seconds).ping()
        except Exception as error:
            raise QueueUnavailableError("worker health check failed") from error
        if not response:
            return QueueHealth(healthy=False, worker_names=())
        pings = cast(dict[str, object], response)
        return QueueHealth(healthy=True, worker_names=tuple(sorted(pings)))


def create_celery_app(settings: IngestionSettings) -> Celery:
    """Build the configured Celery application without opening a connection."""

    app = Celery(
        "multi_agent_ingestion",
        broker=str(settings.redis_url),
        include=("apps.worker.tasks.ingestion",),
    )
    app.conf.update(
        task_default_queue=settings.ingestion_queue_name,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        task_track_started=True,
        task_ignore_result=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        broker_connection_timeout=settings.ingestion_worker_health_timeout_seconds,
        broker_transport_options={
            "visibility_timeout": settings.ingestion_visibility_timeout_seconds,
        },
        task_publish_retry=True,
        task_publish_retry_policy={
            "max_retries": settings.ingestion_max_retries,
            "interval_start": 0,
            "interval_step": 0.2,
            "interval_max": 0.5,
        },
    )
    return app
