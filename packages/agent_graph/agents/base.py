"""Injectable agent boundaries used by the deterministic LangGraph."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from packages.agent_graph.contracts import (
    ResearchEvidence,
    SupervisorPlan,
    SynthesisDraft,
    VerificationResult,
)


class SupervisorAgent(Protocol):
    """Create one schema-constrained plan without authorization authority."""

    def plan(self, query: str, *, max_subqueries: int) -> SupervisorPlan: ...


class ResearchAgent(Protocol):
    """Search only the document identities resolved by deterministic code."""

    def research(
        self,
        queries: tuple[str, ...],
        *,
        user_id: UUID,
        workspace_id: UUID,
        permitted_document_ids: tuple[UUID, ...],
    ) -> tuple[ResearchEvidence, ...]: ...


class WebResearchAgent(Protocol):
    """Fetch external evidence only after deterministic policy approval."""

    def research(self, queries: tuple[str, ...]) -> tuple[ResearchEvidence, ...]: ...


class SynthesisAgent(Protocol):
    """Propose an evidence-bound answer for deterministic validation."""

    def synthesize(
        self,
        query: str,
        evidence: tuple[ResearchEvidence, ...],
        *,
        previous_draft: SynthesisDraft | None,
        feedback: str | None,
    ) -> SynthesisDraft: ...


class VerificationAgent(Protocol):
    """Grade support and completeness without controlling retry limits."""

    def verify(
        self,
        draft: SynthesisDraft,
        evidence: tuple[ResearchEvidence, ...],
    ) -> VerificationResult: ...


class QueryRewriter(Protocol):
    """Rewrite a weak query without deciding how many retries are allowed."""

    def rewrite(self, query: str, *, feedback: str) -> str: ...


class ConversationLoader(Protocol):
    """Load already-authorized, bounded conversation context."""

    def load(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
    ) -> str: ...


class ResultPersister(Protocol):
    """Persist the final result and trajectory through deterministic code."""

    def persist(self, result: object) -> None: ...
