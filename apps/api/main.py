"""FastAPI application factory with versioned routes and stable error contracts."""

from fastapi import FastAPI

from apps.api.errors import register_exception_handlers
from apps.api.middleware import (
    DEFAULT_RATE_LIMIT_RULES,
    FixedWindowRateLimiter,
    RateLimitRule,
    SecurityRateLimitMiddleware,
)
from apps.api.routes import api_router


def create_application(
    *,
    rate_limiter: FixedWindowRateLimiter | None = None,
    rate_limit_rules: tuple[RateLimitRule, ...] = DEFAULT_RATE_LIMIT_RULES,
) -> FastAPI:
    """Build the API without loading configuration or opening service connections."""

    application = FastAPI(
        title="Multi-Agent Full-Stack System API",
        summary="Tenant-scoped multimodal retrieval and agent orchestration API.",
        version="1.0.0",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )
    application.add_middleware(
        SecurityRateLimitMiddleware,
        limiter=rate_limiter or FixedWindowRateLimiter(),
        rules=rate_limit_rules,
    )
    register_exception_handlers(application)
    application.include_router(api_router)
    return application


app = create_application()
