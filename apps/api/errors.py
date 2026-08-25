"""Centralized exception translation with client-safe error payloads."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from apps.api.contracts import ApiError, ApiErrorCode, ErrorResponse, ValidationIssue
from packages.domain import DuplicateEntityError, EntityNotFoundError, WorkspaceAccessError
from packages.observability import safe_exception_summary

LOGGER = logging.getLogger(__name__)


def _response(
    *,
    status_code: int,
    code: ApiErrorCode,
    message: str,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    payload = ErrorResponse(error=ApiError(code=code, message=message))
    return JSONResponse(
        status_code=status_code,
        content=jsonable_encoder(payload),
        headers=headers,
    )


def _validation_response(error: RequestValidationError) -> JSONResponse:
    issues = tuple(
        ValidationIssue(
            location=tuple(item.get("loc", ())),
            message=str(item.get("msg", "Invalid value")),
            error_type=str(item.get("type", "value_error")),
        )
        for item in error.errors()[:100]
    )
    payload = ErrorResponse(
        error=ApiError(
            code=ApiErrorCode.REQUEST_VALIDATION,
            message="Request validation failed",
            issues=issues,
        )
    )
    return JSONResponse(status_code=422, content=jsonable_encoder(payload))


def _http_message(detail: Any) -> str:
    if isinstance(detail, str) and detail.strip():
        return detail
    if isinstance(detail, Mapping):
        message = detail.get("message")
        if isinstance(message, str) and message.strip():
            return message
    return "The request could not be completed"


def register_exception_handlers(application: FastAPI) -> None:
    """Install deterministic domain, validation, HTTP, and redaction handlers."""

    @application.exception_handler(RequestValidationError)
    async def request_validation_handler(
        _request: Request,
        error: RequestValidationError,
    ) -> JSONResponse:
        return _validation_response(error)

    @application.exception_handler(EntityNotFoundError)
    async def not_found_handler(
        _request: Request,
        error: EntityNotFoundError,
    ) -> JSONResponse:
        return _response(
            status_code=404,
            code=ApiErrorCode.NOT_FOUND,
            message=str(error),
        )

    @application.exception_handler(WorkspaceAccessError)
    async def workspace_access_handler(
        _request: Request,
        _error: WorkspaceAccessError,
    ) -> JSONResponse:
        return _response(
            status_code=403,
            code=ApiErrorCode.FORBIDDEN,
            message="Access to this workspace is forbidden",
        )

    @application.exception_handler(DuplicateEntityError)
    async def duplicate_handler(
        _request: Request,
        error: DuplicateEntityError,
    ) -> JSONResponse:
        return _response(
            status_code=409,
            code=ApiErrorCode.CONFLICT,
            message=str(error),
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_handler(
        _request: Request,
        error: StarletteHTTPException,
    ) -> JSONResponse:
        return _response(
            status_code=error.status_code,
            code=(
                ApiErrorCode.UNAUTHORIZED if error.status_code == 401 else ApiErrorCode.HTTP_ERROR
            ),
            message=_http_message(error.detail),
            headers=error.headers,
        )

    @application.exception_handler(Exception)
    async def unexpected_handler(request: Request, error: Exception) -> JSONResponse:
        LOGGER.error(
            "Unhandled API exception for %s %s: %s",
            request.method,
            request.url.path,
            safe_exception_summary(error),
        )
        return _response(
            status_code=500,
            code=ApiErrorCode.INTERNAL,
            message="An internal server error occurred",
        )
