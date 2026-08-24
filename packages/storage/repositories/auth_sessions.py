"""Persistence boundary for revocable authentication sessions."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.domain import AuthSession, DuplicateEntityError


class AuthSessionRepository:
    """Store only token digests and enforce expiry/revocation during lookup."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create(
        self,
        *,
        user_id: UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> AuthSession:
        """Persist one active session for an existing user."""

        auth_session = AuthSession(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        self._session.add(auth_session)
        try:
            self._session.flush()
        except IntegrityError as error:
            raise DuplicateEntityError("authentication session") from error
        return auth_session

    def find_active(self, *, token_hash: str, now: datetime) -> AuthSession | None:
        """Return an unexpired, unrevoked session without leaking lookup failures."""

        return self._session.scalar(
            select(AuthSession).where(
                AuthSession.token_hash == token_hash,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
        )

    def revoke(self, *, token_hash: str, revoked_at: datetime) -> bool:
        """Revoke an active session and report whether one existed."""

        auth_session = self.find_active(token_hash=token_hash, now=revoked_at)
        if auth_session is None:
            return False
        auth_session.revoked_at = revoked_at
        self._session.flush()
        return True
