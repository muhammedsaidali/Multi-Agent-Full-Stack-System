"""Strict contracts for bounded, untrusted conversation memory."""

from __future__ import annotations

from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from packages.domain import MessageRole

MemoryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class MemoryMessage(BaseModel):
    """One prior message eligible for contextual reference resolution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    message_id: UUID
    role: MessageRole
    sequence_number: Annotated[int, Field(gt=0)]
    content: MemoryText
    token_count: Annotated[int, Field(gt=0)]

    @model_validator(mode="after")
    def require_conversational_role(self) -> Self:
        """System and tool records never become untrusted conversational memory."""

        if self.role not in (MessageRole.USER, MessageRole.ASSISTANT):
            raise ValueError("conversation memory accepts only user and assistant messages")
        return self


class MemorySummary(BaseModel):
    """A bounded summary with exact durable source-message identities."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    summary_id: UUID | None = None
    content: MemoryText
    first_sequence_number: Annotated[int, Field(gt=0)]
    last_sequence_number: Annotated[int, Field(gt=0)]
    source_message_ids: tuple[UUID, ...]
    token_count: Annotated[int, Field(gt=0)]

    @model_validator(mode="after")
    def require_valid_sources(self) -> Self:
        """Keep summary provenance unique and sequence bounds coherent."""

        if self.last_sequence_number < self.first_sequence_number:
            raise ValueError("memory summary sequence range is invalid")
        if not self.source_message_ids:
            raise ValueError("memory summary requires source messages")
        if len(set(self.source_message_ids)) != len(self.source_message_ids):
            raise ValueError("memory summary source messages must be unique")
        return self


class ConversationSummaryDraft(BaseModel):
    """Schema-constrained summary text proposed by the model."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    summary: MemoryText


class QueryRewriteDraft(BaseModel):
    """Model proposal before deterministic influence validation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    standalone_query: MemoryText
    is_new_topic: bool
    influencing_message_ids: tuple[UUID, ...] = ()

    @model_validator(mode="after")
    def require_consistent_influences(self) -> Self:
        """New topics cannot claim context and influence IDs cannot repeat."""

        if len(set(self.influencing_message_ids)) != len(self.influencing_message_ids):
            raise ValueError("query rewrite influences must be unique")
        if self.is_new_topic and self.influencing_message_ids:
            raise ValueError("a new topic cannot claim prior-message influence")
        return self


class QueryRewritePrompt(BaseModel):
    """A safe provider request and its only permitted influence identities."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    system_prompt: MemoryText
    user_prompt: MemoryText
    current_query: MemoryText
    allowed_message_ids: tuple[UUID, ...]

    @model_validator(mode="after")
    def require_unique_message_ids(self) -> Self:
        """Prevent ambiguous provenance in model-visible memory."""

        if len(set(self.allowed_message_ids)) != len(self.allowed_message_ids):
            raise ValueError("memory prompt message identifiers must be unique")
        return self


class ValidatedQueryRewrite(BaseModel):
    """A standalone query whose influences were checked against permitted history."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    original_query: MemoryText
    standalone_query: MemoryText
    is_new_topic: bool
    influencing_message_ids: tuple[UUID, ...]
    model_called: bool

    @model_validator(mode="after")
    def require_context_for_follow_up(self) -> Self:
        """Contextual rewrites must identify at least one exact prior message."""

        if self.is_new_topic and self.influencing_message_ids:
            raise ValueError("a new topic cannot retain prior-message influence")
        if not self.is_new_topic and not self.influencing_message_ids:
            raise ValueError("a contextual rewrite requires prior-message influence")
        return self


class MemorySelectionPlan(BaseModel):
    """Deterministic recent-history selection plus incremental-summary work."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    recent_messages: tuple[MemoryMessage, ...]
    messages_to_summarize: tuple[MemoryMessage, ...]
    existing_summary: MemorySummary | None = None
    token_budget: Annotated[int, Field(gt=0)]
    reserved_summary_tokens: Annotated[int, Field(ge=0)]

    @model_validator(mode="after")
    def require_bounded_disjoint_selection(self) -> Self:
        """Recent and summarized inputs cannot overlap or exceed the budget."""

        recent_ids = {item.message_id for item in self.recent_messages}
        summary_ids = {item.message_id for item in self.messages_to_summarize}
        if recent_ids & summary_ids:
            raise ValueError("recent and summary-input messages must be disjoint")
        consumed = sum(item.token_count for item in self.recent_messages)
        if consumed + self.reserved_summary_tokens > self.token_budget:
            raise ValueError("conversation-memory selection exceeds its token budget")
        return self


class ConversationMemoryContext(BaseModel):
    """Bounded contextual memory kept structurally separate from document evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_message_id: UUID
    rewrite: ValidatedQueryRewrite
    recent_messages: tuple[MemoryMessage, ...]
    summary: MemorySummary | None = None
    token_budget: Annotated[int, Field(gt=0)]
    consumed_tokens: Annotated[int, Field(ge=0)]

    @model_validator(mode="after")
    def require_exact_bounded_accounting(self) -> Self:
        """Account for every selected token and prevent summary/recent duplication."""

        expected = sum(item.token_count for item in self.recent_messages)
        if self.summary is not None:
            expected += self.summary.token_count
            if set(self.summary.source_message_ids) & {
                item.message_id for item in self.recent_messages
            }:
                raise ValueError("summary and recent conversation memory must not overlap")
        if self.consumed_tokens != expected:
            raise ValueError("conversation-memory token accounting does not match content")
        if self.consumed_tokens > self.token_budget:
            raise ValueError("conversation-memory context exceeds its token budget")
        return self
