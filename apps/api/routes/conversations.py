"""Authenticated conversation lifecycle and ordered message history endpoints."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from apps.api.dependencies import get_current_user, get_database_session
from packages.domain import Conversation, Message, MessageRole, User, WorkspaceRole
from packages.storage.repositories import (
    AuditEventRepository,
    ConversationRepository,
    WorkspaceRepository,
)

ConversationTitle = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class CreateConversationRequest(BaseModel):
    """Payload for a new workspace-owned conversation."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: UUID
    title: ConversationTitle


class MessageResponse(BaseModel):
    """One ordered message without internal execution metadata."""

    model_config = ConfigDict(extra="forbid", from_attributes=True, frozen=True)

    id: UUID
    role: MessageRole
    sequence_number: int = Field(gt=0)
    content: str
    model_name: str | None
    created_at: datetime


class ConversationResponse(BaseModel):
    """Public active-conversation metadata."""

    model_config = ConfigDict(extra="forbid", from_attributes=True, frozen=True)

    id: UUID
    workspace_id: UUID
    created_by_user_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetailResponse(ConversationResponse):
    """Conversation metadata with its complete ordered message history."""

    messages: tuple[MessageResponse, ...]


class ConversationListResponse(BaseModel):
    """Active conversations ordered by most recently updated first."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[ConversationResponse, ...]
    total: int = Field(ge=0)


router = APIRouter(prefix="/conversations", tags=["conversations"])


def _conversation_response(conversation: Conversation) -> ConversationResponse:
    return ConversationResponse.model_validate(conversation)


def _message_response(message: Message) -> MessageResponse:
    return MessageResponse.model_validate(message)


@router.post("", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
def create_conversation(
    request: CreateConversationRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> ConversationResponse:
    """Create a conversation only for a current workspace member."""

    WorkspaceRepository(session).require_role(
        workspace_id=request.workspace_id,
        user_id=user.id,
        minimum_role=WorkspaceRole.MEMBER,
    )
    conversation = ConversationRepository(session).create(
        workspace_id=request.workspace_id,
        created_by_user_id=user.id,
        title=request.title,
    )
    AuditEventRepository(session).record(
        workspace_id=request.workspace_id,
        actor_user_id=user.id,
        action="conversation.create",
        resource_type="conversation",
        resource_id=conversation.id,
        outcome="success",
    )
    return _conversation_response(conversation)


@router.get("", response_model=ConversationListResponse)
def list_conversations(
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> ConversationListResponse:
    """List conversations only after authorizing the requested workspace."""

    WorkspaceRepository(session).get_for_user(workspace_id=workspace_id, user_id=user.id)
    items = tuple(
        _conversation_response(conversation)
        for conversation in ConversationRepository(session).list_for_workspace(
            workspace_id=workspace_id
        )
    )
    return ConversationListResponse(items=items, total=len(items))


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: UUID,
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> ConversationDetailResponse:
    """Return one authorized conversation with strictly ordered messages."""

    WorkspaceRepository(session).get_for_user(workspace_id=workspace_id, user_id=user.id)
    repository = ConversationRepository(session)
    conversation = repository.get(
        workspace_id=workspace_id,
        conversation_id=conversation_id,
    )
    messages = repository.list_messages(
        workspace_id=workspace_id,
        conversation_id=conversation_id,
    )
    return ConversationDetailResponse(
        **_conversation_response(conversation).model_dump(),
        messages=tuple(_message_response(message) for message in messages),
    )


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: UUID,
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> Response:
    """Soft-delete one conversation without destroying its audit history."""

    WorkspaceRepository(session).require_role(
        workspace_id=workspace_id,
        user_id=user.id,
        minimum_role=WorkspaceRole.MEMBER,
    )
    ConversationRepository(session).soft_delete(
        workspace_id=workspace_id,
        conversation_id=conversation_id,
    )
    AuditEventRepository(session).record(
        workspace_id=workspace_id,
        actor_user_id=user.id,
        action="conversation.delete",
        resource_type="conversation",
        resource_id=conversation_id,
        outcome="success",
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = [
    "ConversationDetailResponse",
    "ConversationListResponse",
    "ConversationResponse",
    "CreateConversationRequest",
    "MessageResponse",
    "router",
]
