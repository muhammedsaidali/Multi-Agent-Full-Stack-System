"""Bounded per-IP and token-hashed request rate limiting."""

from __future__ import annotations

import hashlib
import math
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class RateLimitIdentity(StrEnum):
    """Untrusted request attribute used only after irreversible normalization."""

    IP = "ip"
    AUTHORIZATION = "authorization"


@dataclass(frozen=True, slots=True)
class RateLimitRule:
    """One exact endpoint budget."""

    path: str
    methods: frozenset[str]
    limit: int
    window_seconds: int
    identity: RateLimitIdentity

    def __post_init__(self) -> None:
        if not self.path.startswith("/"):
            raise ValueError("rate-limit path must be absolute")
        if self.limit <= 0 or self.window_seconds <= 0:
            raise ValueError("rate-limit budgets must be positive")


DEFAULT_RATE_LIMIT_RULES = (
    RateLimitRule(
        path="/v1/auth/register",
        methods=frozenset({"POST"}),
        limit=5,
        window_seconds=60,
        identity=RateLimitIdentity.IP,
    ),
    RateLimitRule(
        path="/v1/auth/login",
        methods=frozenset({"POST"}),
        limit=10,
        window_seconds=60,
        identity=RateLimitIdentity.IP,
    ),
    RateLimitRule(
        path="/v1/auth/refresh",
        methods=frozenset({"POST"}),
        limit=20,
        window_seconds=60,
        identity=RateLimitIdentity.IP,
    ),
    RateLimitRule(
        path="/v1/documents/upload",
        methods=frozenset({"POST"}),
        limit=20,
        window_seconds=60,
        identity=RateLimitIdentity.AUTHORIZATION,
    ),
    RateLimitRule(
        path="/v1/chat/stream",
        methods=frozenset({"POST"}),
        limit=30,
        window_seconds=60,
        identity=RateLimitIdentity.AUTHORIZATION,
    ),
)


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    allowed: bool
    retry_after_seconds: int = 0


class FixedWindowRateLimiter:
    """Thread-safe bounded process-local limiter suitable for one API instance."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
    ) -> None:
        if max_keys <= 0:
            raise ValueError("max_keys must be positive")
        self._clock = clock
        self._max_keys = max_keys
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision:
        now = self._clock()
        cutoff = now - window_seconds
        with self._lock:
            if key not in self._events and len(self._events) >= self._max_keys:
                self._prune_expired(cutoff)
                if len(self._events) >= self._max_keys:
                    return RateLimitDecision(False, window_seconds)
            events = self._events.setdefault(key, deque())
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= limit:
                retry_after = max(1, math.ceil(events[0] + window_seconds - now))
                return RateLimitDecision(False, retry_after)
            events.append(now)
            return RateLimitDecision(True)

    def _prune_expired(self, cutoff: float) -> None:
        removable = [
            key for key, events in self._events.items() if not events or events[-1] <= cutoff
        ]
        for key in removable:
            self._events.pop(key, None)


class SecurityRateLimitMiddleware:
    """Apply exact-path budgets without retaining bearer tokens or trusting proxy headers."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        limiter: FixedWindowRateLimiter,
        rules: Iterable[RateLimitRule] = DEFAULT_RATE_LIMIT_RULES,
    ) -> None:
        self._app = app
        self._limiter = limiter
        self._rules = tuple(rules)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        rule = self._matching_rule(str(scope.get("path", "")), str(scope.get("method", "")))
        if rule is None:
            await self._app(scope, receive, send)
            return
        identity = _request_identity(scope, rule.identity)
        key = f"{rule.path}:{rule.identity}:{identity}"
        decision = self._limiter.check(
            key,
            limit=rule.limit,
            window_seconds=rule.window_seconds,
        )
        if decision.allowed:
            await self._app(scope, receive, send)
            return
        response = JSONResponse(
            {"detail": "Rate limit exceeded"},
            status_code=429,
            headers={"Retry-After": str(decision.retry_after_seconds)},
        )
        await response(scope, receive, send)

    def _matching_rule(self, path: str, method: str) -> RateLimitRule | None:
        normalized_method = method.upper()
        return next(
            (
                rule
                for rule in self._rules
                if rule.path == path and normalized_method in rule.methods
            ),
            None,
        )


def _request_identity(scope: Scope, identity: RateLimitIdentity) -> str:
    if identity is RateLimitIdentity.AUTHORIZATION:
        authorization = Headers(scope=scope).get("authorization", "")
        if authorization:
            return hashlib.sha256(authorization.encode()).hexdigest()
    client = scope.get("client")
    host = str(client[0]) if client else "unknown"
    return hashlib.sha256(host.encode()).hexdigest()
