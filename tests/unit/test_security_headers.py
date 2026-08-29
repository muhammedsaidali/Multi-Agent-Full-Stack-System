"""Phase 14 response-header and CORS allowlist tests."""

from fastapi.testclient import TestClient

from apps.api.main import create_application


def test_security_headers_cover_api_errors_and_https_hsts() -> None:
    client = TestClient(create_application(), base_url="https://api.example.test")

    response = client.get("/v1/not-found")

    assert response.status_code == 404
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["strict-transport-security"] == ("max-age=31536000; includeSubDomains")


def test_hsts_is_not_emitted_over_plain_http() -> None:
    response = TestClient(create_application()).get("/openapi.json")

    assert response.status_code == 200
    assert "strict-transport-security" not in response.headers


def test_cors_allows_only_the_configured_browser_origin() -> None:
    client = TestClient(create_application(cors_allowed_origins=("https://app.example.test",)))
    preflight_headers = {
        "Origin": "https://app.example.test",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type",
    }

    allowed = client.options("/v1/chat/stream", headers=preflight_headers)
    rejected = client.options(
        "/v1/chat/stream",
        headers={**preflight_headers, "Origin": "https://evil.example.test"},
    )

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "https://app.example.test"
    assert allowed.headers["access-control-allow-credentials"] == "true"
    assert rejected.status_code == 400
    assert "access-control-allow-origin" not in rejected.headers
    assert rejected.headers["x-content-type-options"] == "nosniff"
