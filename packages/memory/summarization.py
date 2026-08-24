"""Incremental bounded summarization of older conversation turns."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from packages.memory.contracts import (
    ConversationSummaryDraft,
    MemoryMessage,
    MemorySummary,
)
from packages.memory.prompting import build_summary_prompt
from packages.memory.selection import estimate_tokens
from packages.models import ModelResponseError


class StructuredConversationSummarizer(Protocol):
    """Minimal structured-generation boundary for conversation summaries."""

    def generate_structured(
        self,
        prompt: str,
        schema: type[ConversationSummaryDraft],
        *,
        system_prompt: str | None = None,
    ) -> ConversationSummaryDraft: ...


class ConversationSummaryError(RuntimeError):
    """Older conversation history could not form safe bounded memory."""


class ConversationSummarizer:
    """Summarize only a bounded incremental tail of older untrusted turns."""

    def __init__(self, summarizer: StructuredConversationSummarizer) -> None:
        self._summarizer = summarizer

    def summarize(
        self,
        messages: Sequence[MemoryMessage],
        *,
        existing_summary: MemorySummary | None,
        input_token_budget: int,
        output_token_budget: int,
    ) -> MemorySummary:
        """Return a bounded summary with exact provenance for included source messages."""

        selected = _select_summary_tail(messages, token_budget=input_token_budget)
        if not selected:
            raise ConversationSummaryError("no older messages fit the summary input budget")
        system_prompt, user_prompt = build_summary_prompt(
            selected,
            existing_summary=existing_summary,
        )
        try:
            draft = self._summarizer.generate_structured(
                user_prompt,
                ConversationSummaryDraft,
                system_prompt=system_prompt,
            )
        except ModelResponseError as error:
            raise ConversationSummaryError(
                "structured conversation summarization failed after the provider retry limit"
            ) from error
        bounded_content = _truncate_to_token_budget(draft.summary, output_token_budget)
        source_ids = list(existing_summary.source_message_ids if existing_summary else ())
        source_ids.extend(item.message_id for item in selected)
        unique_source_ids = tuple(dict.fromkeys(source_ids))
        first_sequence = (
            existing_summary.first_sequence_number
            if existing_summary is not None
            else selected[0].sequence_number
        )
        return MemorySummary(
            content=bounded_content,
            first_sequence_number=first_sequence,
            last_sequence_number=selected[-1].sequence_number,
            source_message_ids=unique_source_ids,
            token_count=estimate_tokens(bounded_content),
        )


def _select_summary_tail(
    messages: Sequence[MemoryMessage],
    *,
    token_budget: int,
) -> tuple[MemoryMessage, ...]:
    if token_budget <= 0:
        raise ValueError("summary input token budget must be positive")
    selected_reversed: list[MemoryMessage] = []
    remaining = token_budget
    for message in reversed(tuple(messages)):
        if message.token_count > remaining:
            break
        selected_reversed.append(message)
        remaining -= message.token_count
    return tuple(reversed(selected_reversed))


def _truncate_to_token_budget(text: str, token_budget: int) -> str:
    if token_budget <= 0:
        raise ValueError("summary output token budget must be positive")
    normalized = text.strip()
    if estimate_tokens(normalized) <= token_budget:
        return normalized
    character_limit = token_budget * 3
    truncated = normalized[:character_limit].rsplit(" ", 1)[0].strip()
    if not truncated:
        raise ConversationSummaryError("summary output could not fit the configured token budget")
    return truncated
