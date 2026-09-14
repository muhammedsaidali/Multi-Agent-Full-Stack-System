"""Focused verification for the Phase 12 HTTP contract foundation."""

import logging
from typing import Annotated

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from apps.api.main import create_application
from packages.domain import DuplicateEntityError, EntityNotFoundError, WorkspaceAccessError


class ProbeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2)]
    count: Annotated[int, Field(gt=0)]


class ProbeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accepted: bool


def _client() -> TestClient:
    application = create_application()

    @application.post("/v1/probe", response_model=ProbeResponse)
    def probe(_payload: ProbeRequest) -> ProbeResponse:
        return ProbeResponse(accepted=True)

    @application.get("/v1/failure/{kind}")
    def failure(kind: str) -> None:
        if kind == "missing":
            raise EntityNotFoundError("probe")
        if kind == "duplicate":
            raise DuplicateEntityError("probe")
        if kind == "forbidden":
            raise WorkspaceAccessError
        if kind == "http":
            raise HTTPException(status_code=418, detail={"message": "Controlled HTTP failure"})
        raise RuntimeError(
            "database_password=must-never-reach-the-client "
            "Authorization: Bearer must-never-reach-the-log"
        )

    return TestClient(application, raise_server_exceptions=False)


def test_invalid_request_returns_sanitized_structured_issues() -> None:
    response = _client().post(
        "/v1/probe",
        json={"name": " ", "count": 0, "unexpected": "secret request value"},
    )

    assert response.status_code == 422
    payload = response.json()
    assert payload["error"]["code"] == "request_validation_error"
    assert payload["error"]["message"] == "Request validation failed"
    assert {tuple(issue["location"]) for issue in payload["error"]["issues"]} == {
        ("body", "count"),
        ("body", "name"),
        ("body", "unexpected"),
    }
    assert "secret request value" not in response.text
    assert all(
        set(issue) == {"location", "message", "error_type"} for issue in payload["error"]["issues"]
    )


def test_domain_and_http_errors_share_one_stable_envelope() -> None:
    expected = {
        "missing": (404, "not_found"),
        "duplicate": (409, "conflict"),
        "forbidden": (403, "forbidden"),
        "http": (418, "http_error"),
    }

    for kind, (status_code, code) in expected.items():
        response = _client().get(f"/v1/failure/{kind}")
        assert response.status_code == status_code
        assert response.json()["error"]["code"] == code
        assert set(response.json()) == {"error"}


def test_unhandled_exception_is_redacted(caplog: object) -> None:
    with caplog.at_level(logging.ERROR, logger="apps.api.errors"):  # type: ignore[attr-defined]
        response = _client().get("/v1/failure/unexpected")

    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "internal_error",
            "message": "An internal server error occurred",
            "issues": [],
        }
    }
    assert "database_password" not in response.text
    assert "Traceback" not in response.text
    logs = caplog.text  # type: ignore[attr-defined]
    assert "must-never-reach-the-client" not in logs
    assert "must-never-reach-the-log" not in logs
    assert logs.count("[REDACTED]") == 2


def test_application_factory_exposes_accurate_openapi_metadata() -> None:
    client = _client()
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == "Multi-Agent Full-Stack System API"
    assert schema["info"]["version"] == "1.0.0"
    operation = schema["paths"]["/v1/probe"]["post"]
    assert operation["requestBody"]["required"] is True
    assert operation["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ProbeResponse"
    }


def test_liveness_probe_is_stable_and_excluded_from_public_schema() -> None:
    client = _client()

    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}
    assert "/health/live" not in client.get("/openapi.json").json()["paths"]
