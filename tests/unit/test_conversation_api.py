"""Conversation lifecycle, ordered history, and tenant-isolation API tests."""

from collections.abc import Iterator
from dataclasses import dataclass
from sqlite3 import Connection as SQLiteConnection
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.pool import StaticPool

from apps.api.dependencies import get_database_session
from apps.api.main import create_application
from packages.domain import Base, MessageRole, WorkspaceRole
from packages.storage import SessionFactory, create_session_factory, session_scope
from packages.storage.repositories import (
    ConversationRepository,
    UserRepository,
    WorkspaceRepository,
)


@dataclass(frozen=True, slots=True)
class ApiHarness:
    client: TestClient
    session_factory: SessionFactory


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
    application = create_application()

    def test_session() -> Iterator[object]:
        with session_scope(factory) as session:
            yield session

    application.dependency_overrides[get_database_session] = test_session
    with TestClient(application, raise_server_exceptions=False) as client:
        yield ApiHarness(client=client, session_factory=factory)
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


def test_conversation_lifecycle_returns_strictly_ordered_history(api: ApiHarness) -> None:
    token, workspace_id = _identity_and_workspace(api.client, "owner@example.com")
    created = api.client.post(
        "/v1/conversations",
        json={"workspace_id": workspace_id, "title": " Research discussion "},
        headers=_headers(token),
    )
    assert created.status_code == 201
    conversation = created.json()
    assert conversation["title"] == "Research discussion"

    with session_scope(api.session_factory) as session:
        repository = ConversationRepository(session)
        scoped_workspace_id = UUID(conversation["workspace_id"])
        scoped_conversation_id = UUID(conversation["id"])
        repository.add_message(
            workspace_id=scoped_workspace_id,
            conversation_id=scoped_conversation_id,
            role=MessageRole.USER,
            content="What does the paper conclude?",
        )
        repository.add_message(
            workspace_id=scoped_workspace_id,
            conversation_id=scoped_conversation_id,
            role=MessageRole.ASSISTANT,
            content="It concludes that the measured approach is effective.",
            model_name="test-model",
        )

    listed = api.client.get(
        "/v1/conversations",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"] == [conversation]

    detail = api.client.get(
        f"/v1/conversations/{conversation['id']}",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert detail.status_code == 200
    messages = detail.json()["messages"]
    assert [message["sequence_number"] for message in messages] == [1, 2]
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assert messages[1]["model_name"] == "test-model"

    deleted = api.client.delete(
        f"/v1/conversations/{conversation['id']}",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    )
    assert deleted.status_code == 204
    assert (
        api.client.get(
            f"/v1/conversations/{conversation['id']}",
            params={"workspace_id": workspace_id},
            headers=_headers(token),
        ).status_code
        == 404
    )
    assert api.client.get(
        "/v1/conversations",
        params={"workspace_id": workspace_id},
        headers=_headers(token),
    ).json() == {"items": [], "total": 0}


def test_conversation_access_is_tenant_scoped_and_missing_ids_are_stable(
    api: ApiHarness,
) -> None:
    owner_token, workspace_id = _identity_and_workspace(api.client, "owner@example.com")
    outsider_token, _ = _identity_and_workspace(api.client, "outsider@example.com")
    created = api.client.post(
        "/v1/conversations",
        json={"workspace_id": workspace_id, "title": "Owner only"},
        headers=_headers(owner_token),
    ).json()

    forbidden = api.client.get(
        f"/v1/conversations/{created['id']}",
        params={"workspace_id": workspace_id},
        headers=_headers(outsider_token),
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "forbidden"

    missing = api.client.get(
        f"/v1/conversations/{uuid4()}",
        params={"workspace_id": workspace_id},
        headers=_headers(owner_token),
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    invalid = api.client.post(
        "/v1/conversations",
        json={"workspace_id": workspace_id, "title": "   ", "extra": True},
        headers=_headers(owner_token),
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "request_validation_error"


def test_viewer_can_read_but_cannot_create_or_delete_conversations(api: ApiHarness) -> None:
    owner_token, workspace_id = _identity_and_workspace(api.client, "role-owner@example.com")
    viewer_token, _ = _identity_and_workspace(api.client, "role-viewer@example.com")
    with session_scope(api.session_factory) as session:
        viewer = UserRepository(session).get_by_email("role-viewer@example.com")
        WorkspaceRepository(session).add_member(
            workspace_id=UUID(workspace_id),
            user_id=viewer.id,
            role=WorkspaceRole.VIEWER,
        )
    created = api.client.post(
        "/v1/conversations",
        json={"workspace_id": workspace_id, "title": "Owner conversation"},
        headers=_headers(owner_token),
    ).json()

    listed = api.client.get(
        "/v1/conversations",
        params={"workspace_id": workspace_id},
        headers=_headers(viewer_token),
    )
    assert listed.status_code == 200
    assert listed.json()["items"][0]["id"] == created["id"]

    create = api.client.post(
        "/v1/conversations",
        json={"workspace_id": workspace_id, "title": "Viewer conversation"},
        headers=_headers(viewer_token),
    )
    assert create.status_code == 403

    delete = api.client.delete(
        f"/v1/conversations/{created['id']}",
        params={"workspace_id": workspace_id},
        headers=_headers(viewer_token),
    )
    assert delete.status_code == 403


def test_openapi_documents_conversation_lifecycle_contracts(api: ApiHarness) -> None:
    schema = api.client.get("/openapi.json").json()
    assert set(schema["paths"]) >= {
        "/v1/conversations",
        "/v1/conversations/{conversation_id}",
    }
    create = schema["paths"]["/v1/conversations"]["post"]
    detail = schema["paths"]["/v1/conversations/{conversation_id}"]["get"]
    assert create["responses"]["201"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ConversationResponse"
    }
    assert detail["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ConversationDetailResponse"
    }
