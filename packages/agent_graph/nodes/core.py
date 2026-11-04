"""Deterministic and agentic nodes for the bounded LangGraph workflow."""

from __future__ import annotations

import time
from uuid import UUID

from packages.agent_graph.contracts import (
    AgentFailure,
    AgentGraphOutcome,
    AgentGraphResult,
    AgentKind,
    ResearchEvidence,
    ResearchResult,
    TrajectoryEvent,
    TrajectoryStatus,
    VerificationDecision,
)
from packages.agent_graph.dependencies import AgentGraphDependencies
from packages.agent_graph.security import (
    AgentGraphSecurityError,
    resolve_permitted_documents,
    validate_research_evidence,
    validate_synthesis_citations,
)
from packages.agent_graph.state import AgentGraphState
from packages.config import AgentGraphSettings
from packages.models import ModelRateLimitError


class AgentGraphExecutionError(RuntimeError):
    """A bounded graph execution failed safely."""


class AgentGraphNodes:
    """Node implementations with all retry and security decisions kept in code."""

    def __init__(
        self,
        dependencies: AgentGraphDependencies,
        settings: AgentGraphSettings,
    ) -> None:
        self._dependencies = dependencies
        self._settings = settings

    def authenticate_and_authorize(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        request = state["request"]
        if request.authorization.workspace_id.int == 0 or request.authorization.user_id.int == 0:
            raise AgentGraphSecurityError("authenticated user and workspace are required")
        return {"trajectory": (self._event(state, 10, "authenticate_and_authorize"),)}

    def input_guard(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        query = state["request"].query.strip()
        if len(query) > 20_000:
            raise AgentGraphExecutionError("query exceeds the graph input limit")
        return {
            "query": query,
            "trajectory": (self._event(state, 20, "input_guard"),),
        }

    def load_conversation(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        request = state["request"]
        memory = self._dependencies.conversation_loader.load(
            workspace_id=request.authorization.workspace_id,
            conversation_id=request.conversation_id,
            source_message_id=request.source_message_id,
        )
        return {
            "memory_context": memory,
            "trajectory": (self._event(state, 30, "load_conversation"),),
        }

    def supervisor_plan(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        self._require_tool_budget(state, 1)
        plan = self._dependencies.supervisor.plan(
            state["query"],
            max_subqueries=self._settings.agent_graph_max_subqueries,
        )
        if len(plan.subqueries) > self._settings.agent_graph_max_subqueries:
            raise AgentGraphExecutionError("supervisor exceeded the configured subquery limit")
        return {
            "plan": plan,
            "tool_calls": 1,
            "trajectory": (self._event(state, 40, "supervisor_plan"),),
        }

    def resolve_permitted_sources(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        permitted = resolve_permitted_documents(state["request"].authorization)
        return {
            "permitted_document_ids": tuple(str(item) for item in permitted),
            "trajectory": (self._event(state, 50, "resolve_permitted_sources"),),
        }

    def document_research(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        return self._research(state, AgentKind.DOCUMENT, 60)

    def multimodal_research(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        return self._research(state, AgentKind.MULTIMODAL, 70)

    def web_research(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        return self._research(state, AgentKind.WEB, 80)

    def merge_evidence(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        attempt = state.get("retrieval_attempts", 0) + 1
        current = tuple(
            item for item in state.get("research_results", ()) if item.attempt == attempt
        )
        by_identity: dict[UUID, ResearchEvidence] = {}
        for result in current:
            for item in result.evidence:
                existing = by_identity.get(item.evidence_id)
                if existing is None or item.relevance > existing.relevance:
                    by_identity[item.evidence_id] = item
        evidence = tuple(
            sorted(by_identity.values(), key=lambda item: (-item.relevance, str(item.evidence_id)))
        )
        return {
            "evidence": evidence,
            "retrieval_attempts": attempt,
            "trajectory": (self._event(state, 90, "merge_evidence"),),
        }

    def grade_evidence(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        evidence = state.get("evidence", ())
        sufficient = any(item.relevance >= 0.5 for item in evidence)
        feedback = (
            "evidence is sufficient"
            if sufficient
            else "evidence is empty or below the required relevance"
        )
        return {
            "evidence_sufficient": sufficient,
            "grade_feedback": feedback,
            "trajectory": (self._event(state, 100, "grade_evidence"),),
        }

    def rewrite_query(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        rewritten = self._dependencies.query_rewriter.rewrite(
            state["query"],
            feedback=state.get("grade_feedback", "verification requested more evidence"),
        ).strip()
        if not rewritten:
            raise AgentGraphExecutionError("query rewriter returned a blank query")
        cycle = state.get("cycle", 0) + 1
        plan = state["plan"].model_copy(update={"subqueries": (rewritten,)})
        return {
            "cycle": cycle,
            "query": rewritten,
            "plan": plan,
            "trajectory": (self._event(state, 10, "rewrite_query", cycle=cycle),),
        }

    def synthesize(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        self._require_tool_budget(state, 1)
        previous = state.get("draft")
        verification = state.get("verification")
        feedback = verification.feedback if verification is not None else None
        try:
            draft = self._dependencies.synthesis.synthesize(
                state["request"].query,
                state.get("evidence", ()),
                previous_draft=previous,
                feedback=feedback,
            )
        except Exception as error:
            message = (
                "The selected sources were found, but the cloud model is rate-limited. "
                "Please retry later."
                if isinstance(error, ModelRateLimitError)
                else "Answer synthesis failed safely."
            )
            result = self._insufficient_result(state, message)
            return {
                "result": result,
                "tool_calls": 1,
                "trajectory": (
                    self._event(
                        state,
                        120,
                        "synthesis",
                        status=TrajectoryStatus.FAILED,
                        detail=type(error).__name__,
                    ),
                ),
            }
        return {
            "draft": draft,
            "tool_calls": 1,
            "trajectory": (self._event(state, 120, "synthesis"),),
        }

    def verify(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        self._require_tool_budget(state, 1)
        verification = self._dependencies.verification.verify(
            state["draft"],
            state.get("evidence", ()),
        )
        return {
            "verification": verification,
            "tool_calls": 1,
            "trajectory": (self._event(state, 130, "verification"),),
        }

    def prepare_revision(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        revisions = state.get("synthesis_revisions", 0) + 1
        cycle = state.get("cycle", 0) + 1
        return {
            "cycle": cycle,
            "synthesis_revisions": revisions,
            "trajectory": (self._event(state, 20, "prepare_revision", cycle=cycle),),
        }

    def validate_citations(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        draft = state["draft"]
        evidence = state.get("evidence", ())
        valid, invalid_claim_numbers = validate_synthesis_citations(draft, evidence)
        if valid:
            claims = draft.claims
            answer = draft.answer
            outcome = (
                AgentGraphOutcome.PARTIAL if draft.unanswered_parts else AgentGraphOutcome.ANSWERED
            )
        else:
            invalid = set(invalid_claim_numbers)
            claims = tuple(
                claim for index, claim in enumerate(draft.claims, start=1) if index not in invalid
            )
            if not claims:
                result = self._insufficient_result(
                    state,
                    "The generated answer could not be supported by permitted evidence.",
                )
                return {
                    "result": result,
                    "trajectory": (
                        self._event(
                            state,
                            150,
                            "citation_validation",
                            status=TrajectoryStatus.FAILED,
                            detail="unsupported citations rejected",
                        ),
                    ),
                }
            answer = draft.answer
            outcome = AgentGraphOutcome.PARTIAL
        failures = self._failures(state)
        if failures:
            outcome = AgentGraphOutcome.PARTIAL
        result = AgentGraphResult(
            run_id=state["request"].run_id,
            outcome=outcome,
            answer=answer,
            claims=claims,
            evidence=evidence,
            failures=failures,
            trajectory=state.get("trajectory", ()),
            retrieval_attempts=state.get("retrieval_attempts", 0),
            synthesis_revisions=state.get("synthesis_revisions", 0),
            tool_calls=state.get("tool_calls", 0),
        )
        return {
            "result": result,
            "trajectory": (self._event(state, 150, "citation_validation"),),
        }

    def insufficient_evidence(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        research = state.get("research_results", ())
        rate_limited = any((item.error or "").startswith("ModelRateLimitError:") for item in research)
        research_failed = any(item.error is not None for item in research)
        answer = (
            "The cloud model is rate-limited, so document research could not finish. "
            "Please retry later."
            if rate_limited
            else (
                "The selected sources could not be searched successfully. Please retry later."
                if research_failed
                else "The permitted sources do not contain enough evidence to answer this question."
            )
        )
        return {
            "result": self._insufficient_result(state, answer),
            "trajectory": (self._event(state, 150, "insufficient_evidence"),),
        }

    def persist_result(self, state: AgentGraphState) -> AgentGraphState:
        self._require_execution_time(state)
        event = self._event(state, 160, "persist_result")
        trajectory = (*state.get("trajectory", ()), event)
        trajectory = tuple(
            sorted(
                {item.ordinal: item for item in trajectory}.values(),
                key=lambda item: item.ordinal,
            )
        )
        result = state["result"].model_copy(update={"trajectory": trajectory})
        if self._dependencies.persister is not None:
            self._dependencies.persister.persist(result)
        return {"result": result, "trajectory": (event,)}

    def route_after_grade(self, state: AgentGraphState) -> str:
        if state.get("evidence_sufficient", False):
            return "synthesis"
        if any(
            (item.error or "").startswith("ModelRateLimitError:")
            for item in state.get("research_results", ())
        ):
            return "insufficient"
        if state.get("retrieval_attempts", 0) < self._settings.agent_graph_max_retrieval_attempts:
            return "retry"
        return "insufficient"

    @staticmethod
    def route_after_synthesis(state: AgentGraphState) -> str:
        return "persist" if "result" in state else "verification"

    def route_after_verification(self, state: AgentGraphState) -> str:
        verification = state["verification"]
        if (
            verification.decision is VerificationDecision.REVISE
            and state.get("synthesis_revisions", 0)
            < self._settings.agent_graph_max_synthesis_revisions
        ):
            return "revise"
        if (
            verification.decision is VerificationDecision.RETRIEVE
            and state.get("retrieval_attempts", 0)
            < self._settings.agent_graph_max_retrieval_attempts
        ):
            return "retrieve"
        return "citations"

    def _research(
        self,
        state: AgentGraphState,
        agent_kind: AgentKind,
        ordinal: int,
    ) -> AgentGraphState:
        plan = state["plan"]
        authorization = state["request"].authorization
        permitted = tuple(UUID(item) for item in state.get("permitted_document_ids", ()))
        # A selected source is an explicit user request for grounded retrieval. The
        # supervisor may propose only web research, which policy can disable, so do
        # not allow that proposal to bypass the selected-document boundary entirely.
        has_local_research_route = any(
            kind in plan.agents for kind in (AgentKind.DOCUMENT, AgentKind.MULTIMODAL)
        )
        fallback_to_document_research = (
            agent_kind is AgentKind.DOCUMENT
            and bool(permitted)
            and not has_local_research_route
            and not (AgentKind.WEB in plan.agents and authorization.web_research_enabled)
        )
        active = agent_kind in plan.agents or fallback_to_document_research
        if agent_kind is AgentKind.WEB and not authorization.web_research_enabled:
            active = False
        if not active:
            return {
                "trajectory": (
                    self._event(
                        state,
                        ordinal,
                        agent_kind.value,
                        status=TrajectoryStatus.SKIPPED,
                        detail="not selected or not permitted",
                    ),
                )
            }
        self._require_tool_budget(state, 1)
        attempt = state.get("retrieval_attempts", 0) + 1
        try:
            if agent_kind is AgentKind.WEB:
                proposed = self._dependencies.web_research.research(plan.subqueries)
            else:
                agent = (
                    self._dependencies.document_research
                    if agent_kind is AgentKind.DOCUMENT
                    else self._dependencies.multimodal_research
                )
                proposed = agent.research(
                    plan.subqueries,
                    user_id=authorization.user_id,
                    workspace_id=authorization.workspace_id,
                    permitted_document_ids=permitted,
                )
            evidence = validate_research_evidence(
                proposed,
                workspace_id=authorization.workspace_id,
                permitted_document_ids=permitted,
                web_research_enabled=authorization.web_research_enabled,
            )
            result = ResearchResult(
                agent=agent_kind,
                attempt=attempt,
                query=" | ".join(plan.subqueries),
                evidence=evidence,
            )
            event = self._event(state, ordinal, agent_kind.value)
        except Exception as error:
            result = ResearchResult(
                agent=agent_kind,
                attempt=attempt,
                query=" | ".join(plan.subqueries),
                error=f"{type(error).__name__}: research failed safely",
            )
            event = self._event(
                state,
                ordinal,
                agent_kind.value,
                status=TrajectoryStatus.FAILED,
                detail=type(error).__name__,
            )
        return {
            "research_results": (result,),
            "tool_calls": 1,
            "trajectory": (event,),
        }

    def _require_tool_budget(self, state: AgentGraphState, requested: int) -> None:
        if state.get("tool_calls", 0) + requested > self._settings.agent_graph_max_tool_calls:
            raise AgentGraphExecutionError("agent graph tool-call limit reached")

    @staticmethod
    def _require_execution_time(state: AgentGraphState) -> None:
        if time.time() > state["deadline_at"]:
            raise AgentGraphExecutionError("agent graph execution-time limit reached")

    def _event(
        self,
        state: AgentGraphState,
        base_ordinal: int,
        node: str,
        *,
        cycle: int | None = None,
        status: TrajectoryStatus = TrajectoryStatus.SUCCEEDED,
        detail: str = "completed",
    ) -> TrajectoryEvent:
        active_cycle = state.get("cycle", 0) if cycle is None else cycle
        return TrajectoryEvent(
            ordinal=active_cycle * 1000 + base_ordinal,
            node=node,
            status=status,
            detail=detail,
            retrieval_attempt=state.get("retrieval_attempts", 0),
            synthesis_revision=state.get("synthesis_revisions", 0),
        )

    @staticmethod
    def _failures(state: AgentGraphState) -> tuple[AgentFailure, ...]:
        return tuple(
            AgentFailure(agent=item.agent, message=item.error)
            for item in state.get("research_results", ())
            if item.error is not None
        )

    def _insufficient_result(self, state: AgentGraphState, answer: str) -> AgentGraphResult:
        return AgentGraphResult(
            run_id=state["request"].run_id,
            outcome=AgentGraphOutcome.INSUFFICIENT_EVIDENCE,
            answer=answer,
            failures=self._failures(state),
            trajectory=state.get("trajectory", ()),
            retrieval_attempts=state.get("retrieval_attempts", 0),
            synthesis_revisions=state.get("synthesis_revisions", 0),
            tool_calls=min(state.get("tool_calls", 0), 12),
        )
