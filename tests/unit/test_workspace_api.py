"""Workspace HTTP ownership and tenant-isolation acceptance tests."""

from collections.abc import Iterator
from sqlite3 import Connection as SQLiteConnection
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.pool import StaticPool

from apps.api.dependencies import get_database_session
from apps.api.main import create_application
from packages.domain import Base
from packages.storage import create_session_factory, session_scope


@pytest.fixture
def client() -> Iterator[TestClient]:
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
    with TestClient(application, raise_server_exceptions=False) as test_client:
        yield test_client
    engine.dispose()


def _register(client: TestClient, email: str) -> str:
    response = client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "display_name": email.split("@", 1)[0],
            "password": "correct horse battery staple",
        },
    )
    assert response.status_code == 201
    return response.json()["access_token"]


def _authorization(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_workspace_crud_is_scoped_to_authenticated_membership(client: TestClient) -> None:
    owner_token = _register(client, "owner@example.com")
    outsider_token = _register(client, "outsider@example.com")

    created = client.post(
        "/v1/workspaces",
        json={"name": " Research "},
        headers=_authorization(owner_token),
    )
    assert created.status_code == 201
    workspace = created.json()
    assert workspace["name"] == "Research"

    visible = client.get("/v1/workspaces", headers=_authorization(owner_token))
    assert visible.status_code == 200
    assert visible.json()["total"] == 1
    assert [item["id"] for item in visible.json()["items"]] == [workspace["id"]]

    outsider_list = client.get("/v1/workspaces", headers=_authorization(outsider_token))
    assert outsider_list.json() == {"items": [], "total": 0}

    forbidden = client.get(
        f"/v1/workspaces/{workspace['id']}",
        headers=_authorization(outsider_token),
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "forbidden"

    retrieved = client.get(
        f"/v1/workspaces/{workspace['id']}",
        headers=_authorization(owner_token),
    )
    assert retrieved.status_code == 200
    assert retrieved.json() == workspace


def test_workspace_requests_reject_missing_auth_validation_and_unknown_ids(
    client: TestClient,
) -> None:
    assert client.get("/v1/workspaces").status_code == 401
    token = _register(client, "owner@example.com")

    invalid = client.post(
        "/v1/workspaces",
        json={"name": "   ", "unexpected": True},
        headers=_authorization(token),
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "request_validation_error"

    missing = client.get(
        f"/v1/workspaces/{uuid4()}",
        headers=_authorization(token),
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_openapi_documents_workspace_request_and_response_models(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert set(schema["paths"]) >= {"/v1/workspaces", "/v1/workspaces/{workspace_id}"}
    create = schema["paths"]["/v1/workspaces"]["post"]
    assert create["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/CreateWorkspaceRequest"
    }
    assert create["responses"]["201"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/WorkspaceResponse"
    }
