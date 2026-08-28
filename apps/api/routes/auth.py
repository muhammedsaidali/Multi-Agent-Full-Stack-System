"""Registration, login, and authoritative logout endpoints."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, StringConstraints
from sqlalchemy.orm import Session

from apps.api.dependencies import (
    AuthenticatedPrincipal,
    get_current_principal,
    get_database_session,
)
from packages.auth import (
    AuthenticatedSession,
    AuthenticationService,
    InvalidCredentialsError,
    InvalidSessionError,
)
from packages.storage.repositories import AuditEventRepository

DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class RegisterRequest(BaseModel):
    """Credentialed identity creation payload."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    display_name: DisplayName
    password: SecretStr = Field(min_length=12, max_length=128)


class LoginRequest(BaseModel):
    """Email and password login payload."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    """One opaque refresh credential that must rotate after use."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: SecretStr = Field(min_length=32, max_length=512)


class UserResponse(BaseModel):
    """Public identity data safe to return to an authenticated client."""

    model_config = ConfigDict(extra="forbid", from_attributes=True, frozen=True)

    id: UUID
    email: EmailStr
    display_name: str
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    """One bearer token returned only at registration or login."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    refresh_token: str
    refresh_expires_at: datetime
    user: UserResponse


router = APIRouter(prefix="/auth", tags=["authentication"])


def _token_response(result: AuthenticatedSession) -> TokenResponse:
    return TokenResponse(
        access_token=result.access_token,
        expires_at=result.expires_at,
        refresh_token=result.refresh_token,
        refresh_expires_at=result.refresh_expires_at,
        user=UserResponse.model_validate(result.user),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    request: RegisterRequest,
    session: Annotated[Session, Depends(get_database_session)],
) -> TokenResponse:
    """Register a credentialed user and return a new revocable session."""

    result = AuthenticationService(session).register(
        email=str(request.email),
        display_name=request.display_name,
        password=request.password.get_secret_value(),
    )
    AuditEventRepository(session).record(
        actor_user_id=result.user.id,
        action="auth.register",
        resource_type="user",
        resource_id=result.user.id,
        outcome="success",
    )
    return _token_response(result)


@router.post("/login", response_model=TokenResponse)
def login(
    request: LoginRequest,
    session: Annotated[Session, Depends(get_database_session)],
) -> TokenResponse:
    """Exchange valid credentials for a newly issued revocable session."""

    try:
        result = AuthenticationService(session).login(
            email=str(request.email),
            password=request.password.get_secret_value(),
        )
    except InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    AuditEventRepository(session).record(
        actor_user_id=result.user.id,
        action="auth.login",
        resource_type="session",
        outcome="success",
    )
    return _token_response(result)


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: RefreshRequest,
    session: Annotated[Session, Depends(get_database_session)],
) -> TokenResponse:
    """Rotate a valid refresh credential and revoke its complete prior session."""

    try:
        result = AuthenticationService(session).refresh(request.refresh_token.get_secret_value())
    except InvalidSessionError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication session",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    AuditEventRepository(session).record(
        actor_user_id=result.user.id,
        action="auth.refresh",
        resource_type="session",
        outcome="success",
    )
    return _token_response(result)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[Session, Depends(get_database_session)],
) -> Response:
    """Revoke the current bearer token so it cannot be reused."""

    AuthenticationService(session).logout(principal.access_token)
    AuditEventRepository(session).record(
        actor_user_id=principal.user.id,
        action="auth.logout",
        resource_type="session",
        outcome="success",
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = [
    "LoginRequest",
    "RefreshRequest",
    "RegisterRequest",
    "TokenResponse",
    "UserResponse",
    "router",
]
