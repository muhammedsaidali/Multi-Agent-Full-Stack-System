"""Safe standalone-query rewriting over bounded untrusted memory."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from packages.memory.contracts import (
    MemoryMessage,
    MemorySummary,
    QueryRewriteDraft,
    ValidatedQueryRewrite,
)
from packages.memory.prompting import build_query_rewrite_prompt
from packages.models import ModelResponseError


class StructuredQueryRewriter(Protocol):
    """Minimal structured-generation boundary for query rewriting."""

    def generate_structured(
        self,
        prompt: str,
        schema: type[QueryRewriteDraft],
        *,
        system_prompt: str | None = None,
    ) -> QueryRewriteDraft: ...


class QueryRewriteError(RuntimeError):
    """Conversation context could not produce a safe standalone query."""


class QueryRewriteService:
    """Rewrite contextual questions and validate every claimed influence."""

    def __init__(self, rewriter: StructuredQueryRewriter) -> None:
        self._rewriter = rewriter

    def rewrite(
        self,
        current_query: str,
        messages: Sequence[MemoryMessage],
        *,
        summary: MemorySummary | None = None,
    ) -> ValidatedQueryRewrite:
        """Return an independently validated standalone retrieval query."""

        normalized_query = current_query.strip()
        if not normalized_query:
            raise QueryRewriteError("current query must not be blank")
        if not messages and summary is None:
            return ValidatedQueryRewrite(
                original_query=normalized_query,
                standalone_query=normalized_query,
                is_new_topic=True,
                influencing_message_ids=(),
                model_called=False,
            )
        prompt = build_query_rewrite_prompt(normalized_query, messages, summary=summary)
        try:
            draft = self._rewriter.generate_structured(
                prompt.user_prompt,
                QueryRewriteDraft,
                system_prompt=prompt.system_prompt,
            )
        except ModelResponseError as error:
            raise QueryRewriteError(
                "structured query rewriting failed after the provider retry limit"
            ) from error

        allowed_ids = frozenset(prompt.allowed_message_ids)
        proposed_ids = frozenset(draft.influencing_message_ids)
        if not proposed_ids <= allowed_ids:
            raise QueryRewriteError("query rewrite referenced unavailable conversation memory")
        if draft.is_new_topic:
            return ValidatedQueryRewrite(
                original_query=normalized_query,
                standalone_query=normalized_query,
                is_new_topic=True,
                influencing_message_ids=(),
                model_called=True,
            )
        if not draft.influencing_message_ids:
            raise QueryRewriteError("contextual query rewrite did not identify its influences")
        return ValidatedQueryRewrite(
            original_query=normalized_query,
            standalone_query=draft.standalone_query,
            is_new_topic=False,
            influencing_message_ids=draft.influencing_message_ids,
            model_called=True,
        )
