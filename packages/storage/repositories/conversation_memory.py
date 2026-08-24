"""Durable summaries and auditable standalone-query rewrites."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.domain import (
    ConversationSummary,
    EntityNotFoundError,
    Message,
    MessageRole,
    QueryRewrite,
    QueryRewriteInfluence,
)
from packages.storage.repositories.conversations import ConversationRepository


class ConversationMemorySourceError(ValueError):
    """A summary or rewrite referenced invalid conversation history."""


class ConversationMemoryRepository:
    """Persist memory artifacts behind mandatory workspace/conversation keys."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create_summary(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        first_sequence_number: int,
        last_sequence_number: int,
        content: str,
        token_count: int,
        source_message_ids: Sequence[UUID],
        model_name: str,
    ) -> ConversationSummary:
        """Persist one validated summary of prior messages in sequence order."""

        ConversationRepository(self._session).get(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        normalized_content = content.strip()
        normalized_model = model_name.strip()
        if not normalized_content:
            raise ValueError("conversation summary must not be empty")
        if not normalized_model:
            raise ValueError("conversation summary model name must not be empty")
        if first_sequence_number <= 0 or last_sequence_number < first_sequence_number:
            raise ValueError("conversation summary sequence range is invalid")
        if token_count <= 0:
            raise ValueError("conversation summary token count must be positive")

        source_ids = tuple(source_message_ids)
        if not source_ids or len(set(source_ids)) != len(source_ids):
            raise ConversationMemorySourceError(
                "summary source messages must be unique and nonempty"
            )
        messages = list(
            self._session.scalars(
                select(Message)
                .where(
                    Message.workspace_id == workspace_id,
                    Message.conversation_id == conversation_id,
                    Message.id.in_(source_ids),
                    Message.sequence_number >= first_sequence_number,
                    Message.sequence_number <= last_sequence_number,
                )
                .order_by(Message.sequence_number)
            )
        )
        if {message.id for message in messages} != set(source_ids):
            raise ConversationMemorySourceError("summary source is outside the active conversation")
        if (
            messages[0].sequence_number != first_sequence_number
            or messages[-1].sequence_number != last_sequence_number
        ):
            raise ConversationMemorySourceError("summary range must match its source boundaries")

        summary = ConversationSummary(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            first_sequence_number=first_sequence_number,
            last_sequence_number=last_sequence_number,
            content=normalized_content,
            token_count=token_count,
            source_message_ids=[str(message.id) for message in messages],
            model_name=normalized_model,
        )
        self._session.add(summary)
        self._session.flush()
        return summary

    def latest_summary(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        before_sequence_number: int,
    ) -> ConversationSummary | None:
        """Return the newest active-conversation summary before a user query."""

        ConversationRepository(self._session).get(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        return self._session.scalar(
            select(ConversationSummary)
            .where(
                ConversationSummary.workspace_id == workspace_id,
                ConversationSummary.conversation_id == conversation_id,
                ConversationSummary.last_sequence_number < before_sequence_number,
            )
            .order_by(ConversationSummary.last_sequence_number.desc())
            .limit(1)
        )

    def create_rewrite(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
        standalone_query: str,
        is_new_topic: bool,
        influencing_message_ids: Sequence[UUID],
        model_name: str | None,
    ) -> QueryRewrite:
        """Persist a standalone query and exact valid prior-message influences."""

        ConversationRepository(self._session).get(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        source = self._session.scalar(
            select(Message).where(
                Message.workspace_id == workspace_id,
                Message.conversation_id == conversation_id,
                Message.id == source_message_id,
                Message.role == MessageRole.USER,
            )
        )
        if source is None:
            raise EntityNotFoundError("user message")
        normalized_query = standalone_query.strip()
        normalized_model = model_name.strip() if model_name is not None else None
        if not normalized_query:
            raise ValueError("standalone query must not be empty")
        if model_name is not None and not normalized_model:
            raise ValueError("query rewrite model name must not be empty")

        influence_ids = tuple(influencing_message_ids)
        if len(set(influence_ids)) != len(influence_ids):
            raise ConversationMemorySourceError("influencing messages must be unique")
        if is_new_topic and influence_ids:
            raise ConversationMemorySourceError("a new topic cannot cite prior influences")
        influences: list[Message] = []
        if influence_ids:
            influences = list(
                self._session.scalars(
                    select(Message)
                    .where(
                        Message.workspace_id == workspace_id,
                        Message.conversation_id == conversation_id,
                        Message.id.in_(influence_ids),
                        Message.sequence_number < source.sequence_number,
                        Message.role.in_((MessageRole.USER, MessageRole.ASSISTANT)),
                    )
                    .order_by(Message.sequence_number)
                )
            )
            if {message.id for message in influences} != set(influence_ids):
                raise ConversationMemorySourceError(
                    "influencing message is outside the prior active conversation"
                )

        rewrite = QueryRewrite(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            source_message_id=source.id,
            original_query=source.content,
            standalone_query=normalized_query,
            is_new_topic=is_new_topic,
            model_name=normalized_model,
        )
        self._session.add(rewrite)
        self._session.flush()
        for message in influences:
            self._session.add(
                QueryRewriteInfluence(
                    workspace_id=workspace_id,
                    conversation_id=conversation_id,
                    query_rewrite_id=rewrite.id,
                    message_id=message.id,
                )
            )
        self._session.flush()
        return rewrite

    def get_user_message(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        message_id: UUID,
    ) -> Message:
        """Load one active-conversation user message through its workspace."""

        ConversationRepository(self._session).get(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        message = self._session.scalar(
            select(Message).where(
                Message.workspace_id == workspace_id,
                Message.conversation_id == conversation_id,
                Message.id == message_id,
                Message.role == MessageRole.USER,
            )
        )
        if message is None:
            raise EntityNotFoundError("user message")
        return message

    def list_prior_messages(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        before_sequence_number: int,
    ) -> list[Message]:
        """Return only prior user/assistant turns from the active conversation."""

        ConversationRepository(self._session).get(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        return list(
            self._session.scalars(
                select(Message)
                .where(
                    Message.workspace_id == workspace_id,
                    Message.conversation_id == conversation_id,
                    Message.sequence_number < before_sequence_number,
                    Message.role.in_((MessageRole.USER, MessageRole.ASSISTANT)),
                )
                .order_by(Message.sequence_number)
            )
        )

    def get_rewrite(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
    ) -> QueryRewrite:
        """Load one rewrite only through its active owning conversation."""

        ConversationRepository(self._session).get(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        rewrite = self._session.scalar(
            select(QueryRewrite).where(
                QueryRewrite.workspace_id == workspace_id,
                QueryRewrite.conversation_id == conversation_id,
                QueryRewrite.source_message_id == source_message_id,
            )
        )
        if rewrite is None:
            raise EntityNotFoundError("query rewrite")
        return rewrite

    def find_rewrite(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
    ) -> QueryRewrite | None:
        """Find an existing rewrite after validating its active conversation."""

        ConversationRepository(self._session).get(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        return self._session.scalar(
            select(QueryRewrite).where(
                QueryRewrite.workspace_id == workspace_id,
                QueryRewrite.conversation_id == conversation_id,
                QueryRewrite.source_message_id == source_message_id,
            )
        )

    def list_influencing_message_ids(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        query_rewrite_id: UUID,
    ) -> tuple[UUID, ...]:
        """Return influence IDs in original conversation order."""

        ConversationRepository(self._session).get(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        return tuple(
            self._session.scalars(
                select(QueryRewriteInfluence.message_id)
                .join(
                    Message,
                    (Message.workspace_id == QueryRewriteInfluence.workspace_id)
                    & (Message.conversation_id == QueryRewriteInfluence.conversation_id)
                    & (Message.id == QueryRewriteInfluence.message_id),
                )
                .where(
                    QueryRewriteInfluence.workspace_id == workspace_id,
                    QueryRewriteInfluence.conversation_id == conversation_id,
                    QueryRewriteInfluence.query_rewrite_id == query_rewrite_id,
                )
                .order_by(Message.sequence_number)
            )
        )
