"""Secure, revocable application authentication."""

from packages.auth.passwords import hash_password, verify_password
from packages.auth.service import (
    DEFAULT_ACCESS_TOKEN_TTL,
    DEFAULT_REFRESH_TOKEN_TTL,
    DEFAULT_SESSION_TTL,
    MINIMUM_PASSWORD_LENGTH,
    AuthenticatedSession,
    AuthenticationError,
    AuthenticationService,
    InvalidCredentialsError,
    InvalidSessionError,
    digest_access_token,
)

__all__ = [
    "DEFAULT_ACCESS_TOKEN_TTL",
    "DEFAULT_REFRESH_TOKEN_TTL",
    "DEFAULT_SESSION_TTL",
    "MINIMUM_PASSWORD_LENGTH",
    "AuthenticatedSession",
    "AuthenticationError",
    "AuthenticationService",
    "InvalidCredentialsError",
    "InvalidSessionError",
    "digest_access_token",
    "hash_password",
    "verify_password",
]
