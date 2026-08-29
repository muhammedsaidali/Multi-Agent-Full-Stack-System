"""Bounded, checkpointed LangGraph assembly and execution facade."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from typing import Protocol, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from packages.agent_graph.contracts import AgentGraphRequest, AgentGraphResult
from packages.agent_graph.dependencies import AgentGraphDependencies
from packages.agent_graph.nodes import AgentGraphNodes
from packages.agent_graph.state import AgentGraphState
from packages.config import AgentGraphSettings
from packages.observability import Tracer


class StateSnapshot(Protocol):
    """Subset of LangGraph's snapshot contract used by this facade."""

    @property
    def values(self) -> Mapping[str, object]: ...


class CompiledAgentGraph(Protocol):
    """Typed subset of the compiled graph API used by application code."""

    def invoke(
        self,
        input: AgentGraphState | None,
        config: RunnableConfig,
    ) -> AgentGraphState: ...

    def get_state(self, config: RunnableConfig) -> StateSnapshot: ...


class BoundedAgentGraph:
    """Run and resume the project-plan graph through tenant-scoped checkpoints."""

    def __init__(
        self,
        dependencies: AgentGraphDependencies,
        *,
        settings: AgentGraphSettings,
        checkpointer: BaseCheckpointSaver[str],
        interrupt_after: Sequence[str] = (),
    ) -> None:
        self._settings = settings
        self._tracer = dependencies.tracer
        self._compiled = _compile_graph(
            dependencies,
            settings=settings,
            checkpointer=checkpointer,
            interrupt_after=interrupt_after,
        )

    def invoke(self, request: AgentGraphRequest) -> AgentGraphResult | None:
        """Start one run; return None only when a configured checkpoint interrupt pauses it."""

        state: AgentGraphState = {
            "request": request,
            "query": request.query,
            "retrieval_attempts": 0,
            "synthesis_revisions": 0,
            "cycle": 0,
            "deadline_at": time.time() + self._settings.agent_graph_timeout_seconds,
            "tool_calls": 0,
            "research_results": (),
            "trajectory": (),
        }
        attributes = self._request_attributes(request)
        with self._tracer.span("agent_graph.query", attributes=attributes):
            output = self._compiled.invoke(state, self._config(request))
            result = output.get("result")
            _update_result_attributes(attributes, result)
            return result

    def resume(self, request: AgentGraphRequest) -> AgentGraphResult | None:
        """Resume the latest saved checkpoint for the same tenant-owned run."""

        attributes = self._request_attributes(request)
        with self._tracer.span("agent_graph.resume", attributes=attributes):
            output = self._compiled.invoke(None, self._config(request))
            result = output.get("result")
            _update_result_attributes(attributes, result)
            return result

    def saved_state(self, request: AgentGraphRequest) -> AgentGraphState:
        """Return the latest checkpointed values for diagnostics and tests."""

        snapshot = self._compiled.get_state(self._config(request))
        return cast(AgentGraphState, dict(snapshot.values))

    @staticmethod
    def _config(request: AgentGraphRequest) -> RunnableConfig:
        thread_id = (
            f"{request.authorization.workspace_id}:{request.conversation_id}:{request.run_id}"
        )
        return {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": 64,
            "max_concurrency": 3,
        }

    def _request_attributes(self, request: AgentGraphRequest) -> dict[str, object]:
        return {
            "agent_graph_version": self._settings.agent_graph_version,
            "query_characters": len(request.query),
            "requested_document_count": len(request.authorization.requested_document_ids),
            "authorized_document_count": len(request.authorization.authorized_document_ids),
            "web_research_enabled": request.authorization.web_research_enabled,
        }


def _compile_graph(
    dependencies: AgentGraphDependencies,
    *,
    settings: AgentGraphSettings,
    checkpointer: BaseCheckpointSaver[str],
    interrupt_after: Sequence[str],
) -> CompiledAgentGraph:
    nodes = AgentGraphNodes(dependencies, settings)
    graph = StateGraph(AgentGraphState)
    node_functions: dict[str, Callable[[AgentGraphState], AgentGraphState]] = {
        "authenticate_and_authorize": nodes.authenticate_and_authorize,
        "input_guard": nodes.input_guard,
        "load_conversation": nodes.load_conversation,
        "supervisor_plan": nodes.supervisor_plan,
        "resolve_permitted_sources": nodes.resolve_permitted_sources,
        "document_research": nodes.document_research,
        "multimodal_research": nodes.multimodal_research,
        "web_research": nodes.web_research,
        "merge_evidence": nodes.merge_evidence,
        "grade_evidence": nodes.grade_evidence,
        "rewrite_query": nodes.rewrite_query,
        "synthesis": nodes.synthesize,
        "verification": nodes.verify,
        "prepare_revision": nodes.prepare_revision,
        "citation_validation": nodes.validate_citations,
        "insufficient_evidence": nodes.insufficient_evidence,
        "persist_result": nodes.persist_result,
    }
    for name, node in node_functions.items():
        graph.add_node(
            name,
            _traced_node(
                name,
                node,
                tracer=dependencies.tracer,
                graph_version=settings.agent_graph_version,
            ),
        )

    graph.add_edge(START, "authenticate_and_authorize")
    graph.add_edge("authenticate_and_authorize", "input_guard")
    graph.add_edge("input_guard", "load_conversation")
    graph.add_edge("load_conversation", "supervisor_plan")
    graph.add_edge("supervisor_plan", "resolve_permitted_sources")
    for source in ("resolve_permitted_sources", "rewrite_query"):
        graph.add_edge(source, "document_research")
        graph.add_edge(source, "multimodal_research")
        graph.add_edge(source, "web_research")
    for branch in ("document_research", "multimodal_research", "web_research"):
        graph.add_edge(branch, "merge_evidence")
    graph.add_edge("merge_evidence", "grade_evidence")
    graph.add_conditional_edges(
        "grade_evidence",
        nodes.route_after_grade,
        {
            "retry": "rewrite_query",
            "synthesis": "synthesis",
            "insufficient": "insufficient_evidence",
        },
    )
    graph.add_conditional_edges(
        "synthesis",
        nodes.route_after_synthesis,
        {"verification": "verification", "persist": "persist_result"},
    )
    graph.add_conditional_edges(
        "verification",
        nodes.route_after_verification,
        {
            "revise": "prepare_revision",
            "retrieve": "rewrite_query",
            "citations": "citation_validation",
        },
    )
    graph.add_edge("prepare_revision", "synthesis")
    graph.add_edge("citation_validation", "persist_result")
    graph.add_edge("insufficient_evidence", "persist_result")
    graph.add_edge("persist_result", END)
    return cast(
        CompiledAgentGraph,
        graph.compile(
            checkpointer=checkpointer,
            interrupt_after=list(interrupt_after),
            name=settings.agent_graph_version,
        ),
    )


def _traced_node(
    name: str,
    node: Callable[[AgentGraphState], AgentGraphState],
    *,
    tracer: Tracer,
    graph_version: str,
) -> Callable[[AgentGraphState], AgentGraphState]:
    def traced(state: AgentGraphState) -> AgentGraphState:
        attributes: dict[str, object] = {
            "agent_graph_version": graph_version,
            "cycle": state.get("cycle", 0),
            "retrieval_attempts": state.get("retrieval_attempts", 0),
            "synthesis_revisions": state.get("synthesis_revisions", 0),
        }
        with tracer.span(f"agent_graph.{name}", attributes=attributes):
            update = node(state)
            attributes.update(
                {
                    "evidence_count": len(update.get("evidence", ())),
                    "research_result_count": len(update.get("research_results", ())),
                    "trajectory_event_count": len(update.get("trajectory", ())),
                    "has_result": "result" in update,
                }
            )
            return update

    return traced


def _update_result_attributes(
    attributes: dict[str, object], result: AgentGraphResult | None
) -> None:
    if result is None:
        attributes["outcome"] = "paused"
        return
    attributes.update(
        {
            "outcome": result.outcome.value,
            "retrieval_attempts": result.retrieval_attempts,
            "synthesis_revisions": result.synthesis_revisions,
            "tool_calls": result.tool_calls,
            "evidence_count": len(result.evidence),
            "failure_count": len(result.failures),
        }
    )
