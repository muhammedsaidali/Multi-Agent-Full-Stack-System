"""Explicit dependencies for agentic and deterministic graph boundaries."""

from __future__ import annotations

from dataclasses import dataclass

from packages.agent_graph.agents import (
    ConversationLoader,
    QueryRewriter,
    ResearchAgent,
    ResultPersister,
    SupervisorAgent,
    SynthesisAgent,
    VerificationAgent,
    WebResearchAgent,
)


@dataclass(frozen=True, slots=True)
class AgentGraphDependencies:
    """All replaceable services required to assemble the graph."""

    supervisor: SupervisorAgent
    document_research: ResearchAgent
    multimodal_research: ResearchAgent
    web_research: WebResearchAgent
    synthesis: SynthesisAgent
    verification: VerificationAgent
    query_rewriter: QueryRewriter
    conversation_loader: ConversationLoader
    persister: ResultPersister | None = None
