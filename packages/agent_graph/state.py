"""Serializable shared state and deterministic parallel reducers."""

from __future__ import annotations

import operator
from typing import Annotated, TypedDict

from packages.agent_graph.contracts import (
    AgentGraphRequest,
    AgentGraphResult,
    ResearchEvidence,
    ResearchResult,
    SupervisorPlan,
    SynthesisDraft,
    TrajectoryEvent,
    VerificationResult,
)


def merge_research_results(
    current: tuple[ResearchResult, ...],
    update: tuple[ResearchResult, ...],
) -> tuple[ResearchResult, ...]:
    """Combine parallel research outputs without losing prior attempts."""

    return (*current, *update)


def merge_trajectory(
    current: tuple[TrajectoryEvent, ...],
    update: tuple[TrajectoryEvent, ...],
) -> tuple[TrajectoryEvent, ...]:
    """Merge parallel events into one unique, semantic execution order."""

    by_ordinal = {event.ordinal: event for event in (*current, *update)}
    return tuple(by_ordinal[key] for key in sorted(by_ordinal))


class AgentGraphState(TypedDict, total=False):
    """State checkpointed after every LangGraph superstep."""

    request: AgentGraphRequest
    query: str
    memory_context: str
    plan: SupervisorPlan
    permitted_document_ids: tuple[str, ...]
    research_results: Annotated[tuple[ResearchResult, ...], merge_research_results]
    evidence: tuple[ResearchEvidence, ...]
    evidence_sufficient: bool
    grade_feedback: str
    retrieval_attempts: int
    synthesis_revisions: int
    cycle: int
    deadline_at: float
    tool_calls: Annotated[int, operator.add]
    draft: SynthesisDraft
    verification: VerificationResult
    result: AgentGraphResult
    trajectory: Annotated[tuple[TrajectoryEvent, ...], merge_trajectory]
