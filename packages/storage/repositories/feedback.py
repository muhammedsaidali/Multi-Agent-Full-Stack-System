"""Workspace-scoped answer feedback persistence."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.domain import EntityNotFoundError, Feedback, Message, MessageRole
from packages.storage.repositories.workspaces import WorkspaceRepository


class FeedbackRepository:
    """Create or update one member's rating for an assistant answer."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert(
        self,
        *,
        workspace_id: UUID,
        message_id: UUID,
        user_id: UUID,
        rating: int,
        comment: str | None,
    ) -> Feedback:
        """Persist feedback only for a workspace-owned assistant message."""

        WorkspaceRepository(self._session).get_for_user(
            workspace_id=workspace_id,
            user_id=user_id,
        )
        message = self._session.scalar(
            select(Message).where(
                Message.workspace_id == workspace_id,
                Message.id == message_id,
                Message.role == MessageRole.ASSISTANT,
            )
        )
        if message is None:
            raise EntityNotFoundError("assistant message")
        if rating not in (-1, 1):
            raise ValueError("feedback rating must be -1 or 1")
        normalized_comment = comment.strip() if comment is not None else None
        if normalized_comment == "":
            normalized_comment = None
        feedback = self._session.scalar(
            select(Feedback).where(
                Feedback.workspace_id == workspace_id,
                Feedback.message_id == message.id,
                Feedback.user_id == user_id,
            )
        )
        if feedback is None:
            feedback = Feedback(
                workspace_id=workspace_id,
                message_id=message.id,
                user_id=user_id,
                rating=rating,
                comment=normalized_comment,
            )
            self._session.add(feedback)
        else:
            feedback.rating = rating
            feedback.comment = normalized_comment
        self._session.flush()
        return feedback
