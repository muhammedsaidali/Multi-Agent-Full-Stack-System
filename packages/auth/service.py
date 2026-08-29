"""Transactional registration, login, bearer validation, and logout."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe

from sqlalchemy.orm import Session

from packages.auth.passwords import hash_password, verify_password
from packages.domain import EntityNotFoundError, User
from packages.storage.repositories import AuthSessionRepository, UserRepository

MINIMUM_PASSWORD_LENGTH = 12
DEFAULT_ACCESS_TOKEN_TTL = timedelta(minutes=15)
DEFAULT_REFRESH_TOKEN_TTL = timedelta(days=30)
DEFAULT_SESSION_TTL = DEFAULT_ACCESS_TOKEN_TTL
_DUMMY_PASSWORD_HASH = hash_password("not-a-real-user-password")


class AuthenticationError(RuntimeError):
    """Base failure that deliberately hides credential and token details."""


class InvalidCredentialsError(AuthenticationError):
    """Raised when an email/password pair cannot be authenticated."""


class InvalidSessionError(AuthenticationError):
    """Raised when a bearer token is absent, expired, revoked, or unknown."""


@dataclass(frozen=True, slots=True)
class AuthenticatedSession:
    """Raw bearer token returned once with its authenticated user and expiry."""

    user: User
    access_token: str
    expires_at: datetime
    refresh_token: str
    refresh_expires_at: datetime


def digest_access_token(access_token: str) -> str:
    """Derive the fixed-width value used for session persistence and lookup."""

    return sha256(access_token.encode("utf-8")).hexdigest()


class AuthenticationService:
    """Coordinate secure credentials with the existing identity repositories."""

    def __init__(
        self,
        session: Session,
        *,
        session_ttl: timedelta = DEFAULT_SESSION_TTL,
        refresh_ttl: timedelta = DEFAULT_REFRESH_TOKEN_TTL,
    ) -> None:
        if session_ttl <= timedelta(0):
            raise ValueError("session_ttl must be positive")
        if refresh_ttl <= session_ttl:
            raise ValueError("refresh_ttl must be longer than session_ttl")
        self._users = UserRepository(session)
        self._sessions = AuthSessionRepository(session)
        self._session_ttl = session_ttl
        self._refresh_ttl = refresh_ttl

    def register(self, *, email: str, display_name: str, password: str) -> AuthenticatedSession:
        """Create one credentialed user and immediately issue a bearer session."""

        _validate_password(password)
        user = self._users.create(
            email=email,
            display_name=display_name,
            password_hash=hash_password(password),
        )
        return self._issue_session(user)

    def login(self, *, email: str, password: str) -> AuthenticatedSession:
        """Authenticate without revealing whether the email or password failed."""

        try:
            user = self._users.get_by_email(email)
        except (EntityNotFoundError, ValueError) as error:
            verify_password(password, _DUMMY_PASSWORD_HASH)
            raise InvalidCredentialsError("Invalid email or password") from error

        if user.password_hash is None or not verify_password(password, user.password_hash):
            raise InvalidCredentialsError("Invalid email or password")
        return self._issue_session(user)

    def authenticate(self, access_token: str) -> User:
        """Resolve one unexpired, unrevoked token to an active user."""

        if not access_token.strip():
            raise InvalidSessionError("Invalid or expired authentication session")
        now = datetime.now(UTC)
        auth_session = self._sessions.find_active(
            token_hash=digest_access_token(access_token),
            now=now,
        )
        if auth_session is None:
            raise InvalidSessionError("Invalid or expired authentication session")
        try:
            return self._users.get(auth_session.user_id)
        except EntityNotFoundError as error:
            raise InvalidSessionError("Invalid or expired authentication session") from error

    def logout(self, access_token: str) -> None:
        """Revoke the supplied active bearer session immediately."""

        revoked = self._sessions.revoke(
            token_hash=digest_access_token(access_token),
            revoked_at=datetime.now(UTC),
        )
        if not revoked:
            raise InvalidSessionError("Invalid or expired authentication session")

    def refresh(self, refresh_token: str) -> AuthenticatedSession:
        """Rotate one unexpired refresh credential and revoke its prior session."""

        if not refresh_token.strip():
            raise InvalidSessionError("Invalid or expired authentication session")
        now = datetime.now(UTC)
        prior = self._sessions.consume_refresh(
            refresh_token_hash=digest_access_token(refresh_token),
            now=now,
        )
        if prior is None:
            raise InvalidSessionError("Invalid or expired authentication session")
        try:
            user = self._users.get(prior.user_id)
        except EntityNotFoundError as error:
            raise InvalidSessionError("Invalid or expired authentication session") from error
        return self._issue_session(user, now=now)

    def _issue_session(self, user: User, *, now: datetime | None = None) -> AuthenticatedSession:
        issued_at = now or datetime.now(UTC)
        access_token = token_urlsafe(32)
        refresh_token = token_urlsafe(48)
        expires_at = issued_at + self._session_ttl
        refresh_expires_at = issued_at + self._refresh_ttl
        self._sessions.create(
            user_id=user.id,
            token_hash=digest_access_token(access_token),
            expires_at=expires_at,
            refresh_token_hash=digest_access_token(refresh_token),
            refresh_expires_at=refresh_expires_at,
        )
        return AuthenticatedSession(
            user=user,
            access_token=access_token,
            expires_at=expires_at,
            refresh_token=refresh_token,
            refresh_expires_at=refresh_expires_at,
        )


def _validate_password(password: str) -> None:
    if len(password) < MINIMUM_PASSWORD_LENGTH:
        raise ValueError(f"password must contain at least {MINIMUM_PASSWORD_LENGTH} characters")
    if len(password) > 128:
        raise ValueError("password must contain at most 128 characters")
