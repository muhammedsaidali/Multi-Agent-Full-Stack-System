"""Deterministic token-bounded selection of recent and summarized memory."""

from __future__ import annotations

from collections.abc import Sequence

from packages.memory.contracts import MemoryMessage, MemorySelectionPlan, MemorySummary


def estimate_tokens(text: str) -> int:
    """Return a deterministic conservative token estimate for local prompt budgeting."""

    normalized = text.strip()
    if not normalized:
        return 0
    return max(1, (len(normalized.encode("utf-8")) + 2) // 3)


def select_memory(
    messages: Sequence[MemoryMessage],
    *,
    existing_summary: MemorySummary | None,
    token_budget: int,
    recent_message_limit: int,
    summary_token_budget: int,
) -> MemorySelectionPlan:
    """Keep the newest turns and reserve bounded space for an incremental summary."""

    if token_budget <= 0 or recent_message_limit <= 0 or summary_token_budget <= 0:
        raise ValueError("conversation-memory selection limits must be positive")
    if summary_token_budget >= token_budget:
        raise ValueError("summary token budget must be smaller than memory token budget")
    ordered = tuple(sorted(messages, key=lambda item: item.sequence_number))
    if len({item.message_id for item in ordered}) != len(ordered):
        raise ValueError("conversation-memory message identifiers must be unique")
    if len({item.sequence_number for item in ordered}) != len(ordered):
        raise ValueError("conversation-memory sequence numbers must be unique")
    if not ordered:
        return MemorySelectionPlan(
            recent_messages=(),
            messages_to_summarize=(),
            token_budget=token_budget,
            reserved_summary_tokens=0,
        )

    recent_candidates = ordered[-recent_message_limit:]
    provisional_older = ordered[: -len(recent_candidates)] if recent_candidates else ordered
    has_new_older = _new_after_summary(provisional_older, existing_summary)
    reserve = _summary_reserve(
        older=provisional_older,
        existing_summary=existing_summary,
        has_new_older=bool(has_new_older),
        summary_token_budget=summary_token_budget,
    )
    selected_reversed: list[MemoryMessage] = []
    remaining = token_budget - reserve
    for message in reversed(recent_candidates):
        if message.token_count > remaining:
            break
        selected_reversed.append(message)
        remaining -= message.token_count
    recent = tuple(reversed(selected_reversed))
    first_recent_sequence = recent[0].sequence_number if recent else ordered[-1].sequence_number + 1
    older = tuple(item for item in ordered if item.sequence_number < first_recent_sequence)
    new_older = _new_after_summary(older, existing_summary)
    reserve = _summary_reserve(
        older=older,
        existing_summary=existing_summary,
        has_new_older=bool(new_older),
        summary_token_budget=summary_token_budget,
    )

    while recent and sum(item.token_count for item in recent) + reserve > token_budget:
        recent = recent[1:]
        first_recent_sequence = (
            recent[0].sequence_number if recent else ordered[-1].sequence_number + 1
        )
        older = tuple(item for item in ordered if item.sequence_number < first_recent_sequence)
        new_older = _new_after_summary(older, existing_summary)
        reserve = _summary_reserve(
            older=older,
            existing_summary=existing_summary,
            has_new_older=bool(new_older),
            summary_token_budget=summary_token_budget,
        )
    if existing_summary is not None and recent:
        recent = tuple(
            item for item in recent if item.sequence_number > existing_summary.last_sequence_number
        )
        first_recent_sequence = (
            recent[0].sequence_number if recent else ordered[-1].sequence_number + 1
        )
        older = tuple(item for item in ordered if item.sequence_number < first_recent_sequence)
        new_older = _new_after_summary(older, existing_summary)
        reserve = _summary_reserve(
            older=older,
            existing_summary=existing_summary,
            has_new_older=bool(new_older),
            summary_token_budget=summary_token_budget,
        )
    active_summary = existing_summary if older else None
    return MemorySelectionPlan(
        recent_messages=recent,
        messages_to_summarize=new_older,
        existing_summary=active_summary,
        token_budget=token_budget,
        reserved_summary_tokens=reserve,
    )


def _new_after_summary(
    older: Sequence[MemoryMessage],
    existing_summary: MemorySummary | None,
) -> tuple[MemoryMessage, ...]:
    if existing_summary is None:
        return tuple(older)
    return tuple(
        item for item in older if item.sequence_number > existing_summary.last_sequence_number
    )


def _summary_reserve(
    *,
    older: Sequence[MemoryMessage],
    existing_summary: MemorySummary | None,
    has_new_older: bool,
    summary_token_budget: int,
) -> int:
    if not older:
        return 0
    if has_new_older:
        return summary_token_budget
    if existing_summary is not None:
        return min(existing_summary.token_count, summary_token_budget)
    return 0
