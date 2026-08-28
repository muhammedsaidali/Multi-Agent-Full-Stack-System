"""TC-12.1, TC-12.3, and tenant-scoped document API acceptance."""

from collections.abc import Iterator
from dataclasses import dataclass
from sqlite3 import Connection as SQLiteConnection
from uuid import UUID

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
from packages.domain import (
    Asset,
    AssetKind,
    Base,
    VisualAsset,
    VisualAssetType,
    VisualProcessingStatus,
    WorkspaceRole,
)
from packages.ingestion import InMemoryJobQueue
from packages.storage import (
    InMemoryObjectStorage,
    SessionFactory,
    create_session_factory,
    session_scope,
)
from packages.storage.repositories import AuditEventRepository, UserRepository, WorkspaceRepository


@dataclass(frozen=True, slots=True)
class ApiHarness:
    client: TestClient
    queue: InMemoryJobQueue
    session_factory: SessionFactory
    storage: InMemoryObjectStorage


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
        yield ApiHarness(
            client=client,
            queue=queue,
            session_factory=factory,
            storage=storage,
        )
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


def test_upload_returns_durable_document_version_and_job_ids(api: ApiHarness) -> None:
    token, workspace_id = _identity_and_workspace(api.client, "owner@example.com")
    upload = api.client.post(
        "/v1/documents/upload",
        data={"workspace_id": workspace_id, "title": "Research paper"},
        files={"file": ("paper.pdf", b"%PDF-1.7\ncontent\n%%EOF", "application/pdf")},
        headers=_headers(token),
    )
    assert upload.status_code == 202
    submission = upload.json()
    assert all(submission[key] for key in ("document_id", "document_version_id", "job_id"))
    assert submission["document_created"] is True
    assert submission["job_created"] is True
    assert submission["enqueued"] is True

    with session_scope(api.session_factory) as session:
        events = AuditEventRepository(session).list_for_workspace(UUID(workspace_id))
        assert {event.action for event in events} == {"document.upload", "workspace.create"}
        upload_event = next(event for event in events if event.action == "document.upload")
        assert upload_event.resource_id == UUID(submission["document_id"])
        assert "paper.pdf" not in str(upload_event.details)
    assert api.queue.enqueued == [UUID(submission["job_id"])]

    listed = api.client.get(
        "/v1/documents",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    document = listed.json()["items"][0]
    assert document["id"] == submission["document_id"]
    assert document["current_version_id"] == submission["document_version_id"]
    assert document["upload_status"] == "uploaded"

    duplicate = api.client.post(
        "/v1/documents/upload",
        data={"workspace_id": workspace_id, "title": "Duplicate title"},
        files={"file": ("paper.pdf", b"%PDF-1.7\ncontent\n%%EOF", "application/pdf")},
        headers=_headers(token),
    )
    assert duplicate.status_code == 202
    assert duplicate.json()["document_id"] == submission["document_id"]
    assert duplicate.json()["job_id"] == submission["job_id"]
    assert duplicate.json()["document_created"] is False

    reindex = api.client.post(
        f"/v1/documents/{submission['document_id']}/reindex",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert reindex.status_code == 200
    assert reindex.json()["job_id"] == submission["job_id"]
    assert len(api.queue.enqueued) == 3

    deleted = api.client.delete(
        f"/v1/documents/{submission['document_id']}",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert deleted.status_code == 204
    missing = api.client.get(
        f"/v1/documents/{submission['document_id']}",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert missing.status_code == 404


def test_upload_validation_and_cross_tenant_access_are_rejected(api: ApiHarness) -> None:
    owner_token, workspace_id = _identity_and_workspace(api.client, "owner@example.com")
    outsider_token, outsider_workspace_id = _identity_and_workspace(
        api.client, "outsider@example.com"
    )

    invalid = api.client.post(
        "/v1/documents/upload",
        data={"workspace_id": workspace_id, "title": "Fake PDF"},
        files={"file": ("fake.pdf", b"not a pdf", "application/pdf")},
        headers=_headers(owner_token),
    )
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "http_error"

    forbidden = api.client.get(
        "/v1/documents",
        params={"workspace_id": workspace_id},
        headers=_headers(outsider_token),
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "forbidden"

    owner_upload = api.client.post(
        "/v1/documents/upload",
        data={"workspace_id": workspace_id, "title": "Owner document"},
        files={"file": ("owner.pdf", b"%PDF-1.7\nowner\n%%EOF", "application/pdf")},
        headers=_headers(owner_token),
    ).json()
    guessed = api.client.get(
        f"/v1/documents/{owner_upload['document_id']}",
        params={"workspace_id": outsider_workspace_id},
        headers=_headers(outsider_token),
    )
    assert guessed.status_code == 404
    assert str(owner_upload["document_id"]) not in guessed.text


def test_openapi_documents_multipart_upload_and_lifecycle_routes(api: ApiHarness) -> None:
    schema = api.client.get("/openapi.json").json()
    assert set(schema["paths"]) >= {
        "/v1/documents/upload",
        "/v1/documents",
        "/v1/documents/{document_id}",
        "/v1/documents/{document_id}/reindex",
        "/v1/documents/visual-assets/{visual_asset_id}/preview",
    }
    upload = schema["paths"]["/v1/documents/upload"]["post"]
    assert "multipart/form-data" in upload["requestBody"]["content"]
    assert upload["responses"]["202"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/DocumentSubmissionResponse"
    }


def test_visual_preview_is_short_lived_and_workspace_scoped(api: ApiHarness) -> None:
    token, workspace_id = _identity_and_workspace(api.client, "visual-owner@example.com")
    outsider_token, outsider_workspace_id = _identity_and_workspace(
        api.client, "visual-outsider@example.com"
    )
    upload = api.client.post(
        "/v1/documents/upload",
        data={"workspace_id": workspace_id, "title": "Visual report"},
        files={"file": ("report.pdf", b"%PDF-1.7\ncontent\n%%EOF", "application/pdf")},
        headers=_headers(token),
    ).json()
    preview_bytes = b"\x89PNG\r\n\x1a\npreview"
    preview_key = f"workspaces/{workspace_id}/previews/figure.png"
    api.storage.upload(key=preview_key, data=preview_bytes, content_type="image/png")
    with session_scope(api.session_factory) as session:
        asset = Asset(
            workspace_id=UUID(workspace_id),
            document_version_id=UUID(upload["document_version_id"]),
            kind=AssetKind.FIGURE,
            object_key=preview_key,
            media_type="image/png",
            sha256="a" * 64,
            size_bytes=len(preview_bytes),
        )
        session.add(asset)
        session.flush()
        visual = VisualAsset(
            workspace_id=UUID(workspace_id),
            document_version_id=UUID(upload["document_version_id"]),
            original_asset_id=asset.id,
            visual_type=VisualAssetType.DIAGRAM,
            status=VisualProcessingStatus.READY,
            sha256=asset.sha256,
            media_type=asset.media_type,
            processor_version="visual-v1",
        )
        session.add(visual)
        session.flush()
        visual_id = visual.id

    preview = api.client.get(
        f"/v1/documents/visual-assets/{visual_id}/preview",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert preview.status_code == 200
    payload = preview.json()
    assert payload["visual_asset_id"] == str(visual_id)
    assert payload["media_type"] == "image/png"
    assert api.storage.resolve_signed_url(payload["url"]) == preview_bytes

    forbidden = api.client.get(
        f"/v1/documents/visual-assets/{visual_id}/preview",
        params={"workspace_id": workspace_id},
        headers=_headers(outsider_token),
    )
    assert forbidden.status_code == 403

    guessed = api.client.get(
        f"/v1/documents/visual-assets/{visual_id}/preview",
        params={"workspace_id": outsider_workspace_id},
        headers=_headers(outsider_token),
    )
    assert guessed.status_code == 404
    assert "memory://" not in guessed.text


def test_viewer_can_read_but_cannot_upload_delete_or_reindex_documents(
    api: ApiHarness,
) -> None:
    """TC-14.5: a read-only membership cannot mutate document state."""

    owner_token, workspace_id = _identity_and_workspace(api.client, "role-owner@example.com")
    viewer_token, _ = _identity_and_workspace(api.client, "role-viewer@example.com")
    with session_scope(api.session_factory) as session:
        viewer = UserRepository(session).get_by_email("role-viewer@example.com")
        WorkspaceRepository(session).add_member(
            workspace_id=UUID(workspace_id),
            user_id=viewer.id,
            role=WorkspaceRole.VIEWER,
        )

    uploaded = api.client.post(
        "/v1/documents/upload",
        data={"workspace_id": workspace_id, "title": "Owner document"},
        files={"file": ("owner.pdf", b"%PDF-1.7\nowner\n%%EOF", "application/pdf")},
        headers=_headers(owner_token),
    )
    assert uploaded.status_code == 202
    document_id = uploaded.json()["document_id"]

    listed = api.client.get(
        "/v1/documents",
        params={"workspace_id": workspace_id},
        headers=_headers(viewer_token),
    )
    assert listed.status_code == 200
    assert listed.json()["items"][0]["id"] == document_id

    get_document = api.client.get(
        f"/v1/documents/{document_id}",
        params={"workspace_id": workspace_id},
        headers=_headers(viewer_token),
    )
    assert get_document.status_code == 200

    queue_count = len(api.queue.enqueued)
    reindex = api.client.post(
        f"/v1/documents/{document_id}/reindex",
        params={"workspace_id": workspace_id},
        headers=_headers(viewer_token),
    )
    assert reindex.status_code == 403
    assert len(api.queue.enqueued) == queue_count

    delete = api.client.delete(
        f"/v1/documents/{document_id}",
        params={"workspace_id": workspace_id},
        headers=_headers(viewer_token),
    )
    assert delete.status_code == 403

    upload = api.client.post(
        "/v1/documents/upload",
        data={"workspace_id": workspace_id, "title": "Viewer document"},
        files={"file": ("viewer.pdf", b"%PDF-1.7\nviewer\n%%EOF", "application/pdf")},
        headers=_headers(viewer_token),
    )
    assert upload.status_code == 403
