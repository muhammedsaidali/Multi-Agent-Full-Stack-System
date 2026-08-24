"""Persistent, token-bounded conversation-memory orchestration."""

from __future__ import annotations

from uuid import UUID

from packages.config import ConversationMemorySettings
from packages.domain import ConversationSummary, Message, QueryRewrite
from packages.memory.contracts import (
    ConversationMemoryContext,
    MemoryMessage,
    MemorySummary,
    ValidatedQueryRewrite,
)
from packages.memory.rewriting import QueryRewriteError, QueryRewriteService
from packages.memory.selection import estimate_tokens, select_memory
from packages.memory.summarization import ConversationSummarizer, ConversationSummaryError
from packages.storage.repositories import (
    ConversationMemoryRepository,
    ConversationMemorySourceError,
)


class ConversationMemoryError(RuntimeError):
    """A persisted user turn could not produce safe bounded conversation context."""


class ConversationMemoryService:
    """Load, summarize, rewrite, validate, and persist one conversation turn."""

    def __init__(
        self,
        repository: ConversationMemoryRepository,
        rewriter: QueryRewriteService,
        summarizer: ConversationSummarizer,
        *,
        settings: ConversationMemorySettings,
        model_name: str,
    ) -> None:
        normalized_model = model_name.strip()
        if not normalized_model:
            raise ValueError("conversation-memory model name must not be empty")
        self._repository = repository
        self._rewriter = rewriter
        self._summarizer = summarizer
        self._settings = settings
        self._model_name = normalized_model

    def prepare(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
    ) -> ConversationMemoryContext:
        """Prepare and durably audit bounded context for one persisted user message."""

        source = self._repository.get_user_message(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            message_id=source_message_id,
        )
        prior = tuple(
            _memory_message(message)
            for message in self._repository.list_prior_messages(
                workspace_id=workspace_id,
                conversation_id=conversation_id,
                before_sequence_number=source.sequence_number,
            )
        )
        stored_summary = self._repository.latest_summary(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            before_sequence_number=source.sequence_number,
        )
        existing_summary = _memory_summary(stored_summary) if stored_summary is not None else None
        plan = select_memory(
            prior,
            existing_summary=existing_summary,
            token_budget=self._settings.conversation_memory_token_budget,
            recent_message_limit=self._settings.conversation_memory_recent_messages,
            summary_token_budget=self._settings.conversation_summary_token_budget,
        )
        summary = plan.existing_summary
        if plan.messages_to_summarize:
            try:
                proposed = self._summarizer.summarize(
                    plan.messages_to_summarize,
                    existing_summary=plan.existing_summary,
                    input_token_budget=self._settings.conversation_memory_token_budget,
                    output_token_budget=self._settings.conversation_summary_token_budget,
                )
                persisted = self._repository.create_summary(
                    workspace_id=workspace_id,
                    conversation_id=conversation_id,
                    first_sequence_number=proposed.first_sequence_number,
                    last_sequence_number=proposed.last_sequence_number,
                    content=proposed.content,
                    token_count=proposed.token_count,
                    source_message_ids=proposed.source_message_ids,
                    model_name=self._model_name,
                )
            except (ConversationSummaryError, ConversationMemorySourceError) as error:
                raise ConversationMemoryError("conversation summarization failed safely") from error
            summary = _memory_summary(persisted)

        stored_rewrite = self._repository.find_rewrite(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            source_message_id=source.id,
        )
        if stored_rewrite is None:
            try:
                rewrite = self._rewriter.rewrite(
                    source.content,
                    plan.recent_messages,
                    summary=summary,
                )
                persisted_rewrite = self._repository.create_rewrite(
                    workspace_id=workspace_id,
                    conversation_id=conversation_id,
                    source_message_id=source.id,
                    standalone_query=rewrite.standalone_query,
                    is_new_topic=rewrite.is_new_topic,
                    influencing_message_ids=rewrite.influencing_message_ids,
                    model_name=self._model_name if rewrite.model_called else None,
                )
            except (QueryRewriteError, ConversationMemorySourceError) as error:
                raise ConversationMemoryError("standalone query rewriting failed safely") from error
        else:
            persisted_rewrite = stored_rewrite
            rewrite = _validated_stored_rewrite(
                persisted_rewrite,
                self._repository.list_influencing_message_ids(
                    workspace_id=workspace_id,
                    conversation_id=conversation_id,
                    query_rewrite_id=persisted_rewrite.id,
                ),
            )
        consumed = sum(item.token_count for item in plan.recent_messages)
        if summary is not None:
            consumed += summary.token_count
        return ConversationMemoryContext(
            source_message_id=source.id,
            rewrite=rewrite,
            recent_messages=plan.recent_messages,
            summary=summary,
            token_budget=self._settings.conversation_memory_token_budget,
            consumed_tokens=consumed,
        )


def _memory_message(message: Message) -> MemoryMessage:
    return MemoryMessage(
        message_id=message.id,
        role=message.role,
        sequence_number=message.sequence_number,
        content=message.content,
        token_count=estimate_tokens(message.content),
    )


def _memory_summary(summary: ConversationSummary) -> MemorySummary:
    try:
        source_ids = tuple(UUID(item) for item in summary.source_message_ids)
    except (TypeError, ValueError) as error:
        raise ConversationMemoryError(
            "persisted conversation summary provenance is invalid"
        ) from error
    return MemorySummary(
        summary_id=summary.id,
        content=summary.content,
        first_sequence_number=summary.first_sequence_number,
        last_sequence_number=summary.last_sequence_number,
        source_message_ids=source_ids,
        token_count=summary.token_count,
    )


def _validated_stored_rewrite(
    rewrite: QueryRewrite,
    influences: tuple[UUID, ...],
) -> ValidatedQueryRewrite:
    return ValidatedQueryRewrite(
        original_query=rewrite.original_query,
        standalone_query=rewrite.standalone_query,
        is_new_topic=rewrite.is_new_topic,
        influencing_message_ids=influences,
        model_called=False,
    )
