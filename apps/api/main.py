"""FastAPI application factory with versioned routes and stable error contracts."""

from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware

from apps.api.errors import register_exception_handlers
from apps.api.middleware import (
    DEFAULT_RATE_LIMIT_RULES,
    FixedWindowRateLimiter,
    RateLimitRule,
    SecurityHeadersMiddleware,
    SecurityRateLimitMiddleware,
)
from apps.api.routes import api_router


def create_application(
    *,
    rate_limiter: FixedWindowRateLimiter | None = None,
    rate_limit_rules: tuple[RateLimitRule, ...] = DEFAULT_RATE_LIMIT_RULES,
    cors_allowed_origins: tuple[str, ...] = (),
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
    if cors_allowed_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=list(cors_allowed_origins),
            allow_credentials=True,
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Accept", "Last-Event-ID"],
            expose_headers=["Retry-After", "Cache-Control"],
            max_age=600,
        )
    application.add_middleware(SecurityHeadersMiddleware)
    register_exception_handlers(application)

    @application.get(
        "/health/live",
        include_in_schema=False,
        status_code=status.HTTP_200_OK,
    )
    def liveness() -> dict[str, str]:
        """Confirm that the API process can accept HTTP requests."""

        return {"status": "healthy"}

    application.include_router(api_router)
    return application


app = create_application()
