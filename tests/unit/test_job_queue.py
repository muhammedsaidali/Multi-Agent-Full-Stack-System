"""Tests for deterministic and Celery-backed ingestion queue boundaries."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID

import pytest
from celery import Celery

from packages.config import IngestionSettings
from packages.ingestion import (
    CeleryJobQueue,
    InMemoryJobQueue,
    QueueUnavailableError,
    create_celery_app,
)

JOB_ID = UUID("00000000-0000-0000-0000-000000000005")


class FakeInspector:
    def __init__(self, response: dict[str, object] | None) -> None:
        self.response = response

    def ping(self) -> dict[str, object] | None:
        return self.response


class FakeControl:
    def __init__(self) -> None:
        self.revoked: list[tuple[str, bool]] = []
        self.ping_response: dict[str, object] | None = {"worker@tests": {"ok": "pong"}}

    def revoke(self, task_id: str, *, terminate: bool) -> None:
        self.revoked.append((task_id, terminate))

    def inspect(self, *, timeout: float) -> FakeInspector:
        del timeout
        return FakeInspector(self.ping_response)


class FakeCelery:
    def __init__(self) -> None:
        self.control = FakeControl()
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def send_task(self, name: str, **options: Any) -> SimpleNamespace:
        self.sent.append((name, options))
        return SimpleNamespace(id=options["task_id"])


def test_in_memory_queue_retains_duplicate_deliveries_and_cancellation() -> None:
    now = datetime(2026, 8, 19, 12, 0, tzinfo=UTC)
    queue = InMemoryJobQueue(clock=lambda: now)

    first = queue.enqueue(JOB_ID)
    second = queue.enqueue(JOB_ID)
    queue.cancel(JOB_ID)

    assert first == second
    assert queue.enqueued == [JOB_ID, JOB_ID]
    assert queue.cancelled == {JOB_ID}
    assert queue.health().healthy


def test_unavailable_queue_has_controlled_failures() -> None:
    queue = InMemoryJobQueue(available=False)

    with pytest.raises(QueueUnavailableError):
        queue.enqueue(JOB_ID)
    with pytest.raises(QueueUnavailableError):
        queue.cancel(JOB_ID)
    assert queue.health().healthy is False


def test_celery_queue_uses_job_id_for_idempotent_delivery_identity() -> None:
    app = FakeCelery()
    queue = CeleryJobQueue(
        cast(Celery, app),
        queue_name="ingestion",
        max_publish_retries=3,
        health_timeout_seconds=1,
        clock=lambda: datetime(2026, 8, 19, 12, 0, tzinfo=UTC),
    )

    message = queue.enqueue(JOB_ID)
    queue.cancel(JOB_ID)

    name, options = app.sent[0]
    assert name == "multi_agent.ingestion.process"
    assert options["task_id"] == str(JOB_ID)
    assert options["queue"] == "ingestion"
    assert options["retry_policy"]["max_retries"] == 3
    assert message.message_id == str(JOB_ID)
    assert app.control.revoked == [(str(JOB_ID), False)]
    assert queue.health().worker_names == ("worker@tests",)


def test_celery_app_is_configured_for_durable_fair_delivery() -> None:
    settings = IngestionSettings()

    app = create_celery_app(settings)

    assert app.conf.task_default_queue == "ingestion"
    assert app.conf.task_acks_late is True
    assert app.conf.task_reject_on_worker_lost is True
    assert app.conf.worker_prefetch_multiplier == 1
    assert app.conf.broker_transport_options["visibility_timeout"] == 3600
