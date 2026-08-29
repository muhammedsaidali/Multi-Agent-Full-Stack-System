"""Authenticated workspace creation and tenant-scoped lookup endpoints."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from apps.api.dependencies import get_current_user, get_database_session
from packages.domain import User, Workspace
from packages.storage.repositories import AuditEventRepository, WorkspaceRepository

WorkspaceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class CreateWorkspaceRequest(BaseModel):
    """Payload for one owner-created workspace."""

    model_config = ConfigDict(extra="forbid")

    name: WorkspaceName


class WorkspaceResponse(BaseModel):
    """Public workspace data with explicit ownership."""

    model_config = ConfigDict(extra="forbid", from_attributes=True, frozen=True)

    id: UUID
    owner_user_id: UUID
    name: str
    created_at: datetime
    updated_at: datetime


class WorkspaceListResponse(BaseModel):
    """Deterministically ordered workspaces visible to the current user."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[WorkspaceResponse, ...]
    total: int = Field(ge=0)


router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _workspace_response(workspace: Workspace) -> WorkspaceResponse:
    return WorkspaceResponse.model_validate(workspace)


@router.post("", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
def create_workspace(
    request: CreateWorkspaceRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> WorkspaceResponse:
    """Create a workspace and owner membership in the request transaction."""

    workspace = WorkspaceRepository(session).create_with_owner(
        owner_user_id=user.id,
        name=request.name,
    )
    AuditEventRepository(session).record(
        workspace_id=workspace.id,
        actor_user_id=user.id,
        action="workspace.create",
        resource_type="workspace",
        resource_id=workspace.id,
        outcome="success",
    )
    return _workspace_response(workspace)


@router.get("", response_model=WorkspaceListResponse)
def list_workspaces(
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> WorkspaceListResponse:
    """List only active workspaces where the current user has membership."""

    items = tuple(
        _workspace_response(workspace)
        for workspace in WorkspaceRepository(session).list_for_user(user.id)
    )
    return WorkspaceListResponse(items=items, total=len(items))


@router.get("/{workspace_id}", response_model=WorkspaceResponse)
def get_workspace(
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> WorkspaceResponse:
    """Return one workspace only through a verified membership lookup."""

    workspace = WorkspaceRepository(session).get_for_user(
        workspace_id=workspace_id,
        user_id=user.id,
    )
    return _workspace_response(workspace)


__all__ = [
    "CreateWorkspaceRequest",
    "WorkspaceListResponse",
    "WorkspaceResponse",
    "router",
]
