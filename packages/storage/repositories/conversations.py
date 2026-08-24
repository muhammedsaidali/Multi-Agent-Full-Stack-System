"""Workspace-scoped conversations and ordered messages."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from packages.domain import (
    Conversation,
    EntityNotFoundError,
    Message,
    MessageRole,
    WorkspaceAccessError,
    WorkspaceMember,
)
from packages.storage.repositories.workspaces import WorkspaceRepository


class ConversationRepository:
    """Persist conversations with mandatory workspace filters."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create(self, *, workspace_id: UUID, created_by_user_id: UUID, title: str) -> Conversation:
        """Create a conversation for an active workspace member."""

        WorkspaceRepository(self._session).get(workspace_id)
        membership = self._session.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == created_by_user_id,
            )
        )
        if membership is None:
            raise WorkspaceAccessError
        normalized_title = title.strip()
        if not normalized_title:
            raise ValueError("conversation title must not be empty")
        conversation = Conversation(
            workspace_id=workspace_id,
            created_by_user_id=created_by_user_id,
            title=normalized_title,
        )
        self._session.add(conversation)
        self._session.flush()
        return conversation

    def get(self, *, workspace_id: UUID, conversation_id: UUID) -> Conversation:
        """Return an active conversation only through its owning workspace."""

        conversation = self._get_active(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            lock=False,
        )
        if conversation is None:
            raise EntityNotFoundError("conversation")
        return conversation

    def list_for_workspace(self, *, workspace_id: UUID) -> list[Conversation]:
        """Return active conversations without exposing another workspace."""

        WorkspaceRepository(self._session).get(workspace_id)
        return list(
            self._session.scalars(
                select(Conversation)
                .where(
                    Conversation.workspace_id == workspace_id,
                    Conversation.deleted_at.is_(None),
                )
                .order_by(Conversation.updated_at.desc(), Conversation.id)
            )
        )

    def update_title(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        title: str,
    ) -> Conversation:
        """Update a title only inside the active owning workspace."""

        conversation = self.get(workspace_id=workspace_id, conversation_id=conversation_id)
        normalized_title = title.strip()
        if not normalized_title:
            raise ValueError("conversation title must not be empty")
        conversation.title = normalized_title
        self._session.flush()
        return conversation

    def soft_delete(self, *, workspace_id: UUID, conversation_id: UUID) -> Conversation:
        """Hide a conversation while retaining its durable audit history."""

        conversation = self.get(workspace_id=workspace_id, conversation_id=conversation_id)
        conversation.deleted_at = datetime.now(UTC)
        self._session.flush()
        return conversation

    def add_message(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        role: MessageRole,
        content: str,
        model_name: str | None = None,
    ) -> Message:
        """Append one ordered message to a workspace-owned conversation."""

        conversation = self._get_active(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            lock=True,
        )
        if conversation is None:
            raise EntityNotFoundError("conversation")
        normalized_content = content.strip()
        if not normalized_content:
            raise ValueError("message content must not be empty")
        last_sequence = self._session.scalar(
            select(func.max(Message.sequence_number)).where(
                Message.workspace_id == workspace_id,
                Message.conversation_id == conversation_id,
            )
        )
        message = Message(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            role=role,
            sequence_number=(last_sequence or 0) + 1,
            content=normalized_content,
            model_name=model_name,
        )
        self._session.add(message)
        self._session.flush()
        return message

    def list_messages(self, *, workspace_id: UUID, conversation_id: UUID) -> list[Message]:
        """Return messages only after validating the scoped conversation."""

        self.get(workspace_id=workspace_id, conversation_id=conversation_id)
        return list(
            self._session.scalars(
                select(Message)
                .where(
                    Message.workspace_id == workspace_id,
                    Message.conversation_id == conversation_id,
                )
                .order_by(Message.sequence_number)
            )
        )

    def _get_active(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        lock: bool,
    ) -> Conversation | None:
        statement = select(Conversation).where(
            Conversation.workspace_id == workspace_id,
            Conversation.id == conversation_id,
            Conversation.deleted_at.is_(None),
        )
        if lock:
            statement = statement.with_for_update()
        return self._session.scalar(statement)
