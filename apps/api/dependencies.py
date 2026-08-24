"""Lazy transactional, authentication, and model dependencies."""

from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from packages.auth import AuthenticationService, InvalidSessionError
from packages.config import load_persistence_settings
from packages.domain import User
from packages.models import ModelGateway, create_model_gateway
from packages.storage import (
    SessionFactory,
    create_database_engine,
    create_session_factory,
    session_scope,
)

_BEARER = HTTPBearer(auto_error=False)


@dataclass(frozen=True, slots=True)
class AuthenticatedPrincipal:
    """Authenticated user and the raw request token needed for logout."""

    user: User
    access_token: str


@lru_cache(maxsize=1)
def get_session_factory() -> SessionFactory:
    """Build the process session factory lazily from persistence settings."""

    engine = create_database_engine(load_persistence_settings())
    return create_session_factory(engine)


def get_database_session() -> Iterator[Session]:
    """Provide one committing transaction per HTTP request."""

    with session_scope(get_session_factory()) as session:
        yield session


def get_current_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_BEARER)],
    session: Annotated[Session, Depends(get_database_session)],
) -> AuthenticatedPrincipal:
    """Resolve a bearer token or return a generic, challenge-bearing 401."""

    if credentials is None or credentials.scheme.casefold() != "bearer":
        raise _unauthorized()
    try:
        user = AuthenticationService(session).authenticate(credentials.credentials)
    except InvalidSessionError as error:
        raise _unauthorized() from error
    return AuthenticatedPrincipal(user=user, access_token=credentials.credentials)


def get_current_user(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
) -> User:
    """Expose only the authenticated user to normal protected routes."""

    return principal.user


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication is required",
        headers={"WWW-Authenticate": "Bearer"},
    )


@lru_cache(maxsize=1)
def get_model_gateway() -> ModelGateway:
    """Return the process gateway without initializing it during import."""

    return create_model_gateway()
