"""Ingestion job status, cancellation, and tenant-isolation API tests."""

from collections.abc import Iterator
from dataclasses import dataclass
from sqlite3 import Connection as SQLiteConnection
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.pool import StaticPool

from apps.api.dependencies import (
    get_database_session,
    get_ingestion_max_retries,
    get_job_queue,
    get_object_storage,
    get_upload_max_bytes,
)
from apps.api.main import create_application
from packages.domain import Base
from packages.ingestion import InMemoryJobQueue
from packages.storage import InMemoryObjectStorage, create_session_factory, session_scope


@dataclass(frozen=True, slots=True)
class ApiHarness:
    client: TestClient
    queue: InMemoryJobQueue


@pytest.fixture
def api() -> Iterator[ApiHarness]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection: SQLiteConnection, _record: object) -> None:
        connection.create_function("char_length", 1, len)
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    storage = InMemoryObjectStorage(bucket="documents", signing_key=b"test-signing-key")
    queue = InMemoryJobQueue()
    application = create_application()

    def test_session() -> Iterator[object]:
        with session_scope(factory) as session:
            yield session

    application.dependency_overrides.update(
        {
            get_database_session: test_session,
            get_object_storage: lambda: storage,
            get_job_queue: lambda: queue,
            get_upload_max_bytes: lambda: 1024,
            get_ingestion_max_retries: lambda: 2,
        }
    )
    with TestClient(application, raise_server_exceptions=False) as client:
        yield ApiHarness(client=client, queue=queue)
    engine.dispose()


def _identity_and_workspace(client: TestClient, email: str) -> tuple[str, str]:
    registered = client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "display_name": email.split("@", 1)[0],
            "password": "correct horse battery staple",
        },
    )
    token = registered.json()["access_token"]
    workspace = client.post(
        "/v1/workspaces",
        json={"name": f"{email} workspace"},
        headers={"Authorization": f"Bearer {token}"},
    )
    return token, workspace.json()["id"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _upload(api: ApiHarness, *, token: str, workspace_id: str) -> dict[str, object]:
    response = api.client.post(
        "/v1/documents/upload",
        data={"workspace_id": workspace_id, "title": "Research paper"},
        files={"file": ("paper.pdf", b"%PDF-1.7\ncontent\n%%EOF", "application/pdf")},
        headers=_headers(token),
    )
    assert response.status_code == 202
    return response.json()


def test_job_status_and_cancellation_are_durable_before_queue_signal(api: ApiHarness) -> None:
    token, workspace_id = _identity_and_workspace(api.client, "owner@example.com")
    submission = _upload(api, token=token, workspace_id=workspace_id)
    job_id = str(submission["job_id"])

    status_response = api.client.get(
        f"/v1/ingestion-jobs/{job_id}",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "queued"
    assert status_response.json()["stage"] == "queued"
    assert "last_error" not in status_response.json()

    cancelled = api.client.post(
        f"/v1/ingestion-jobs/{job_id}/cancel",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["cancelled"] is True
    assert cancelled.json()["queue_signalled"] is True
    assert cancelled.json()["job"]["status"] == "cancelled"
    assert cancelled.json()["job"]["completed_at"] is not None
    assert api.queue.cancelled == {UUID(job_id)}

    persisted = api.client.get(
        f"/v1/ingestion-jobs/{job_id}",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert persisted.json()["status"] == "cancelled"


def test_queue_failure_does_not_undo_cancellation(api: ApiHarness) -> None:
    token, workspace_id = _identity_and_workspace(api.client, "owner@example.com")
    job_id = str(_upload(api, token=token, workspace_id=workspace_id)["job_id"])
    api.queue.available = False

    response = api.client.post(
        f"/v1/ingestion-jobs/{job_id}/cancel",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert response.status_code == 200
    assert response.json()["cancelled"] is True
    assert response.json()["queue_signalled"] is False

    persisted = api.client.get(
        f"/v1/ingestion-jobs/{job_id}",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert persisted.json()["status"] == "cancelled"


def test_job_lookup_enforces_membership_and_stable_not_found(api: ApiHarness) -> None:
    owner_token, workspace_id = _identity_and_workspace(api.client, "owner@example.com")
    outsider_token, _ = _identity_and_workspace(api.client, "outsider@example.com")
    job_id = str(_upload(api, token=owner_token, workspace_id=workspace_id)["job_id"])

    forbidden = api.client.get(
        f"/v1/ingestion-jobs/{job_id}",
        params={"workspace_id": workspace_id},
        headers=_headers(outsider_token),
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "forbidden"

    missing = api.client.get(
        f"/v1/ingestion-jobs/{uuid4()}",
        params={"workspace_id": workspace_id},
        headers=_headers(owner_token),
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_openapi_documents_ingestion_status_and_cancel_contracts(api: ApiHarness) -> None:
    schema = api.client.get("/openapi.json").json()
    path = schema["paths"]["/v1/ingestion-jobs/{job_id}"]
    cancel = schema["paths"]["/v1/ingestion-jobs/{job_id}/cancel"]["post"]
    assert path["get"]["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/IngestionJobResponse"
    }
    assert cancel["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/IngestionCancellationResponse"
    }
