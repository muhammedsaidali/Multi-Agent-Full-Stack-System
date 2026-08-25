"""Phase 14 API rate-limit behavior and privacy tests."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.api.main import create_application
from apps.api.middleware import (
    FixedWindowRateLimiter,
    RateLimitIdentity,
    RateLimitRule,
)


def _rule(path: str, identity: RateLimitIdentity, *, limit: int = 2) -> RateLimitRule:
    return RateLimitRule(
        path=path,
        methods=frozenset({"POST"}),
        limit=limit,
        window_seconds=60,
        identity=identity,
    )


def test_repeated_sensitive_requests_return_429_and_retry_after() -> None:
    """TC-14.13: repeated login attempts are bounded by untrusted client IP."""

    application = create_application(
        rate_limiter=FixedWindowRateLimiter(clock=lambda: 10.0),
        rate_limit_rules=(_rule("/v1/auth/login", RateLimitIdentity.IP),),
    )
    client = TestClient(application)

    assert client.post("/v1/auth/login", json={}).status_code == 422
    assert client.post("/v1/auth/login", json={}).status_code == 422
    limited = client.post("/v1/auth/login", json={})

    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "60"
    assert limited.json() == {"detail": "Rate limit exceeded"}


def test_authorization_limits_are_per_token_without_storing_raw_token() -> None:
    limiter = FixedWindowRateLimiter(clock=lambda: 10.0)
    application = create_application(
        rate_limiter=limiter,
        rate_limit_rules=(_rule("/v1/rate-probe", RateLimitIdentity.AUTHORIZATION, limit=1),),
    )

    @application.post("/v1/rate-probe")
    def rate_probe() -> dict[str, bool]:
        return {"accepted": True}

    client = TestClient(application)
    first_token = "Bearer secret-first-token"
    second_token = "Bearer secret-second-token"

    assert client.post("/v1/rate-probe", headers={"Authorization": first_token}).status_code == 200
    assert client.post("/v1/rate-probe", headers={"Authorization": first_token}).status_code == 429
    assert client.post("/v1/rate-probe", headers={"Authorization": second_token}).status_code == 200
    assert "secret-first-token" not in repr(limiter._events)
    assert "secret-second-token" not in repr(limiter._events)


def test_budget_recovers_after_window_expiry() -> None:
    now = [10.0]
    application: FastAPI = create_application(
        rate_limiter=FixedWindowRateLimiter(clock=lambda: now[0]),
        rate_limit_rules=(_rule("/v1/window-probe", RateLimitIdentity.IP, limit=1),),
    )

    @application.post("/v1/window-probe")
    def window_probe() -> dict[str, bool]:
        return {"accepted": True}

    client = TestClient(application)
    assert client.post("/v1/window-probe").status_code == 200
    assert client.post("/v1/window-probe").status_code == 429
    now[0] += 60
    assert client.post("/v1/window-probe").status_code == 200
