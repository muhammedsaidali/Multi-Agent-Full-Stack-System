"""TC-12.1 and TC-12.2 authentication HTTP acceptance tests."""

from collections.abc import Iterator
from sqlite3 import Connection as SQLiteConnection

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.pool import StaticPool

from apps.api.dependencies import get_database_session
from apps.api.main import create_application
from packages.domain import Base
from packages.storage import create_session_factory, session_scope


@pytest.fixture
def database_engine() -> Iterator[Engine]:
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
    yield engine
    engine.dispose()


@pytest.fixture
def client(database_engine: Engine) -> Iterator[TestClient]:
    factory = create_session_factory(database_engine)
    application = create_application()

    def test_session() -> Iterator[object]:
        with session_scope(factory) as session:
            yield session

    application.dependency_overrides[get_database_session] = test_session
    with TestClient(application, raise_server_exceptions=False) as test_client:
        yield test_client


def test_register_login_logout_and_revocation_contract(client: TestClient) -> None:
    payload = {
        "email": "person@example.com",
        "display_name": "Example Person",
        "password": "correct horse battery staple",
    }
    response = client.post("/v1/auth/register", json=payload)
    assert response.status_code == 201
    registered = response.json()
    first_token = registered["access_token"]
    first_refresh = registered["refresh_token"]
    assert registered["token_type"] == "bearer"
    assert registered["refresh_expires_at"] > registered["expires_at"]
    assert registered["user"]["email"] == "person@example.com"
    assert "password" not in response.text

    duplicate = client.post("/v1/auth/register", json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "conflict"

    wrong_password = client.post(
        "/v1/auth/login",
        json={"email": payload["email"], "password": "incorrect password"},
    )
    assert wrong_password.status_code == 401
    assert wrong_password.json()["error"]["code"] == "unauthorized"
    assert wrong_password.headers["www-authenticate"] == "Bearer"

    login = client.post(
        "/v1/auth/login",
        json={"email": payload["email"], "password": payload["password"]},
    )
    assert login.status_code == 200
    second_token = login.json()["access_token"]
    assert second_token != first_token

    refreshed = client.post(
        "/v1/auth/refresh",
        json={"refresh_token": first_refresh},
    )
    assert refreshed.status_code == 200
    refreshed_payload = refreshed.json()
    assert refreshed_payload["access_token"] != first_token
    assert refreshed_payload["refresh_token"] != first_refresh
    reused_refresh = client.post(
        "/v1/auth/refresh",
        json={"refresh_token": first_refresh},
    )
    assert reused_refresh.status_code == 401

    revoked_access = client.post(
        "/v1/auth/logout",
        headers={"Authorization": f"Bearer {first_token}"},
    )
    assert revoked_access.status_code == 401

    logged_out = client.post(
        "/v1/auth/logout",
        headers={"Authorization": f"Bearer {second_token}"},
    )
    assert logged_out.status_code == 204
    assert logged_out.content == b""

    reused = client.post(
        "/v1/auth/logout",
        headers={"Authorization": f"Bearer {second_token}"},
    )
    assert reused.status_code == 401
    assert reused.json()["error"]["code"] == "unauthorized"


def test_missing_bearer_and_invalid_registration_are_safely_rejected(
    client: TestClient,
) -> None:
    unauthorized = client.post("/v1/auth/logout")
    assert unauthorized.status_code == 401
    assert unauthorized.json() == {
        "error": {
            "code": "unauthorized",
            "message": "Authentication is required",
            "issues": [],
        }
    }
    assert unauthorized.headers["www-authenticate"] == "Bearer"

    invalid = client.post(
        "/v1/auth/register",
        json={
            "email": "not-an-email",
            "display_name": "Person",
            "password": "short",
        },
    )
    assert invalid.status_code == 422
    body = invalid.json()
    assert body["error"]["code"] == "request_validation_error"
    assert "not-an-email" not in str(body)
    assert all(
        set(issue) == {"location", "message", "error_type"} for issue in body["error"]["issues"]
    )


def test_openapi_documents_all_authentication_contracts(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert set(schema["paths"]) >= {
        "/v1/auth/register",
        "/v1/auth/login",
        "/v1/auth/refresh",
        "/v1/auth/logout",
    }
    register = schema["paths"]["/v1/auth/register"]["post"]
    assert register["requestBody"]["required"] is True
    assert register["responses"]["201"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/TokenResponse"
    }
    refresh = schema["paths"]["/v1/auth/refresh"]["post"]
    assert refresh["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/RefreshRequest"
    }
