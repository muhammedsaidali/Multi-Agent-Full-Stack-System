"""Shared request-independent response contracts for the HTTP boundary."""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ErrorText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ApiErrorCode(StrEnum):
    """Stable machine-readable categories returned to API clients."""

    REQUEST_VALIDATION = "request_validation_error"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    FORBIDDEN = "forbidden"
    UNAUTHORIZED = "unauthorized"
    HTTP_ERROR = "http_error"
    INTERNAL = "internal_error"


class ValidationIssue(BaseModel):
    """Sanitized location and reason for one invalid request field."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    location: tuple[str | int, ...]
    message: ErrorText
    error_type: ErrorText


class ApiError(BaseModel):
    """One stable error payload without request values or stack details."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: ApiErrorCode
    message: ErrorText
    issues: Annotated[tuple[ValidationIssue, ...], Field(max_length=100)] = ()


class ErrorResponse(BaseModel):
    """Envelope used by every JSON API error response."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    error: ApiError
