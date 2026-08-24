"""Repository for normalized application identities."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.domain import DuplicateEntityError, EntityNotFoundError, User


def _required_text(value: str, field: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field} must not be empty")
    return normalized


class UserRepository:
    """Persist and retrieve users through an injected transaction session."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create(
        self,
        *,
        email: str,
        display_name: str,
        password_hash: str | None = None,
    ) -> User:
        """Create one user after deterministic email normalization."""

        user = User(
            email=_required_text(email, "email").casefold(),
            display_name=_required_text(display_name, "display_name"),
            password_hash=password_hash,
        )
        self._session.add(user)
        try:
            self._session.flush()
        except IntegrityError as error:
            raise DuplicateEntityError("user email") from error
        return user

    def get(self, user_id: UUID) -> User:
        """Return one active user or a stable not-found failure."""

        user = self._session.scalar(
            select(User).where(User.id == user_id, User.is_active.is_(True))
        )
        if user is None:
            raise EntityNotFoundError("user")
        return user

    def get_by_email(self, email: str) -> User:
        """Look up an active user using the same normalization as creation."""

        normalized = _required_text(email, "email").casefold()
        user = self._session.scalar(
            select(User).where(User.email == normalized, User.is_active.is_(True))
        )
        if user is None:
            raise EntityNotFoundError("user")
        return user
