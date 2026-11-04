"""TC-11.1 through TC-11.14 bounded LangGraph workflow verification."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from packages.agent_graph import (
    AgentGraphAuthorization,
    AgentGraphDependencies,
    AgentGraphExecutionError,
    AgentGraphOutcome,
    AgentGraphRequest,
    AgentGraphSecurityError,
    AgentKind,
    BoundedAgentGraph,
    EvidenceSource,
    ResearchEvidence,
    SupervisorPlan,
    SynthesisClaim,
    SynthesisDraft,
    VerificationDecision,
    VerificationResult,
    checkpoint_serializer,
)
from packages.agent_graph.nodes import AgentGraphNodes
from packages.config import AgentGraphSettings
from packages.models import ModelRateLimitError
from packages.observability import InMemorySpanSink, Tracer
from packages.retrieval import RerankingError


@dataclass
class FakeSupervisor:
    plan_value: SupervisorPlan
    calls: int = 0

    def plan(self, query: str, *, max_subqueries: int) -> SupervisorPlan:
        assert query
        assert len(self.plan_value.subqueries) <= max_subqueries
        self.calls += 1
        return self.plan_value


@dataclass
class FakeResearch:
    source: EvidenceSource
    results: deque[tuple[ResearchEvidence, ...]] = field(default_factory=deque)
    error: Exception | None = None
    barrier: Barrier | None = None
    calls: list[tuple[tuple[str, ...], tuple[UUID, ...]]] = field(default_factory=list)

    def research(
        self,
        queries: tuple[str, ...],
        *,
        user_id: UUID,
        workspace_id: UUID,
        permitted_document_ids: tuple[UUID, ...],
    ) -> tuple[ResearchEvidence, ...]:
        assert user_id
        self.calls.append((queries, permitted_document_ids))
        if self.barrier is not None:
            self.barrier.wait(timeout=2)
        if self.error is not None:
            raise self.error
        if self.results:
            return self.results.popleft()
        return (
            _local_evidence(
                self.source,
                permitted_document_ids[0],
                workspace_id=workspace_id,
            ),
        )


@dataclass
class FakeWebResearch:
    evidence: tuple[ResearchEvidence, ...]
    calls: list[tuple[str, ...]] = field(default_factory=list)

    def research(self, queries: tuple[str, ...]) -> tuple[ResearchEvidence, ...]:
        self.calls.append(queries)
        return self.evidence


@dataclass
class FakeSynthesis:
    drafts: deque[SynthesisDraft] = field(default_factory=deque)
    calls: int = 0
    error: Exception | None = None

    def synthesize(
        self,
        query: str,
        evidence: tuple[ResearchEvidence, ...],
        *,
        previous_draft: SynthesisDraft | None,
        feedback: str | None,
    ) -> SynthesisDraft:
        assert query
        self.calls += 1
        if self.error is not None:
            raise self.error
        if self.drafts:
            return self.drafts.popleft()
        return SynthesisDraft(
            answer="Supported answer.",
            claims=(
                SynthesisClaim(
                    text="Supported answer.",
                    evidence_ids=(evidence[0].evidence_id,),
                ),
            ),
        )


@dataclass
class FakeVerifier:
    decisions: deque[VerificationDecision] = field(
        default_factory=lambda: deque((VerificationDecision.PASS,))
    )
    calls: int = 0

    def verify(
        self,
        draft: SynthesisDraft,
        evidence: tuple[ResearchEvidence, ...],
    ) -> VerificationResult:
        assert draft.answer
        assert evidence
        self.calls += 1
        decision = self.decisions.popleft() if self.decisions else VerificationDecision.PASS
        return VerificationResult(decision=decision, feedback=f"verifier: {decision.value}")


@dataclass
class FakeRewriter:
    calls: int = 0

    def rewrite(self, query: str, *, feedback: str) -> str:
        assert feedback
        self.calls += 1
        return f"{query} rewritten"


class FakeMemory:
    def load(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
    ) -> str:
        assert workspace_id and conversation_id and source_message_id
        return "bounded conversation context"


@dataclass
class FakePersister:
    results: list[object] = field(default_factory=list)

    def persist(self, result: object) -> None:
        self.results.append(result)


@dataclass
class Harness:
    graph: BoundedAgentGraph
    supervisor: FakeSupervisor
    document: FakeResearch
    multimodal: FakeResearch
    web: FakeWebResearch
    synthesis: FakeSynthesis
    verifier: FakeVerifier
    rewriter: FakeRewriter
    persister: FakePersister


def test_direct_factual_route_skips_unnecessary_agents() -> None:
    harness = _harness((AgentKind.DOCUMENT,))

    result = harness.graph.invoke(_request())

    assert result is not None and result.outcome is AgentGraphOutcome.ANSWERED
    assert len(harness.document.calls) == 1
    assert not harness.multimodal.calls
    assert not harness.web.calls


def test_synthesis_rate_limit_is_not_reported_as_missing_document_evidence() -> None:
    harness = _harness((AgentKind.DOCUMENT,))
    harness.synthesis.error = ModelRateLimitError(120)

    result = harness.graph.invoke(_request())

    assert result is not None
    assert result.outcome is AgentGraphOutcome.INSUFFICIENT_EVIDENCE
    assert "rate-limited" in result.answer
    assert any(
        step.node == "synthesis" and step.detail == "ModelRateLimitError"
        for step in result.trajectory
    )


def test_research_rate_limit_stops_without_false_missing_evidence_message() -> None:
    harness = _harness((AgentKind.DOCUMENT,))
    harness.document.error = ModelRateLimitError(120)

    result = harness.graph.invoke(_request())

    assert result is not None
    assert result.outcome is AgentGraphOutcome.INSUFFICIENT_EVIDENCE
    assert "rate-limited" in result.answer
    assert len(harness.document.calls) == 1


def test_reranking_failure_is_not_reported_as_missing_document_evidence() -> None:
    harness = _harness((AgentKind.DOCUMENT,))
    harness.document.error = RerankingError("incomplete private score set")

    result = harness.graph.invoke(_request())

    assert result is not None
    assert result.outcome is AgentGraphOutcome.INSUFFICIENT_EVIDENCE
    assert result.answer == (
        "The selected sources could not be searched successfully. Please retry later."
    )
    assert "private score set" not in result.answer
    assert len(harness.document.calls) == 2


def test_visual_route_invokes_multimodal_agent() -> None:
    harness = _harness((AgentKind.MULTIMODAL,))

    result = harness.graph.invoke(_request())

    assert result is not None and result.evidence[0].source is EvidenceSource.VISUAL
    assert len(harness.multimodal.calls) == 1
    assert not harness.document.calls


def test_comparison_route_preserves_subqueries_and_merges_agents() -> None:
    harness = _harness(
        (AgentKind.DOCUMENT, AgentKind.MULTIMODAL),
        subqueries=("Compare revenue", "Compare margins"),
    )

    result = harness.graph.invoke(_request())

    assert result is not None and len(result.evidence) == 2
    assert harness.document.calls[0][0] == ("Compare revenue", "Compare margins")
    assert harness.multimodal.calls[0][0] == ("Compare revenue", "Compare margins")


def test_document_only_question_never_invokes_web() -> None:
    harness = _harness((AgentKind.DOCUMENT,))

    harness.graph.invoke(_request(web_enabled=True))

    assert not harness.web.calls


def test_selected_documents_force_document_research_when_plan_only_selects_web() -> None:
    """A disabled web route must not bypass the user's selected sources."""

    harness = _harness((AgentKind.WEB,))

    result = harness.graph.invoke(_request(web_enabled=False))

    assert result is not None and result.outcome is AgentGraphOutcome.ANSWERED
    assert len(harness.document.calls) == 1
    assert not harness.web.calls


def test_web_agent_runs_only_when_policy_allows_it() -> None:
    denied = _harness((AgentKind.WEB,))
    allowed = _harness((AgentKind.WEB,))

    denied_result = denied.graph.invoke(
        _request(
            web_enabled=False,
            authorized_document_ids=(),
            requested_document_ids=(),
        )
    )
    allowed_result = allowed.graph.invoke(_request(web_enabled=True))

    assert denied_result is not None
    assert denied_result.outcome is AgentGraphOutcome.INSUFFICIENT_EVIDENCE
    assert not denied.web.calls
    assert allowed_result is not None and allowed_result.outcome is AgentGraphOutcome.ANSWERED
    assert len(allowed.web.calls) == 1


def test_weak_retrieval_is_rewritten_and_retried_once() -> None:
    document_id = uuid4()
    harness = _harness((AgentKind.DOCUMENT,), document_id=document_id)
    harness.document.results.extend(
        (
            (_local_evidence(EvidenceSource.DOCUMENT, document_id, relevance=0.1),),
            (_local_evidence(EvidenceSource.DOCUMENT, document_id, relevance=0.9),),
        )
    )

    result = harness.graph.invoke(_request(document_id=document_id))

    assert result is not None and result.retrieval_attempts == 2
    assert harness.rewriter.calls == 1
    assert len(harness.document.calls) == 2


def test_retry_limit_stops_persistently_weak_retrieval() -> None:
    document_id = uuid4()
    harness = _harness((AgentKind.DOCUMENT,), document_id=document_id)
    harness.document.results.extend(
        (
            (_local_evidence(EvidenceSource.DOCUMENT, document_id, relevance=0.1),),
            (_local_evidence(EvidenceSource.DOCUMENT, document_id, relevance=0.1),),
        )
    )

    result = harness.graph.invoke(_request(document_id=document_id))

    assert result is not None and result.outcome is AgentGraphOutcome.INSUFFICIENT_EVIDENCE
    assert result.retrieval_attempts == 2
    assert len(harness.document.calls) == 2


def test_unsupported_synthesis_claim_triggers_one_revision() -> None:
    document_id = uuid4()
    evidence = _local_evidence(EvidenceSource.DOCUMENT, document_id)
    harness = _harness((AgentKind.DOCUMENT,), document_id=document_id)
    harness.document.results.append((evidence,))
    harness.synthesis.drafts.extend(
        (
            SynthesisDraft(
                answer="Unsupported first draft.",
                claims=(SynthesisClaim(text="bad", evidence_ids=(uuid4(),)),),
            ),
            SynthesisDraft(
                answer="Supported revision.",
                claims=(SynthesisClaim(text="good", evidence_ids=(evidence.evidence_id,)),),
            ),
        )
    )
    harness.verifier.decisions = deque((VerificationDecision.REVISE, VerificationDecision.PASS))

    result = harness.graph.invoke(_request(document_id=document_id))

    assert result is not None and result.synthesis_revisions == 1
    assert harness.synthesis.calls == 2
    assert harness.verifier.calls == 2


def test_revision_limit_prevents_unbounded_critic_loop() -> None:
    harness = _harness((AgentKind.DOCUMENT,))
    harness.verifier.decisions = deque((VerificationDecision.REVISE, VerificationDecision.REVISE))

    result = harness.graph.invoke(_request())

    assert result is not None and result.synthesis_revisions == 1
    assert harness.synthesis.calls == 2
    assert harness.verifier.calls == 2


def test_multimodal_failure_returns_controlled_partial_answer() -> None:
    harness = _harness((AgentKind.DOCUMENT, AgentKind.MULTIMODAL))
    harness.multimodal.error = RuntimeError("vision provider unavailable")

    result = harness.graph.invoke(_request())

    assert result is not None and result.outcome is AgentGraphOutcome.PARTIAL
    assert result.failures and result.failures[0].agent is AgentKind.MULTIMODAL
    assert "vision provider unavailable" not in result.failures[0].message


def test_document_and_visual_research_execute_in_parallel() -> None:
    barrier = Barrier(2)
    harness = _harness((AgentKind.DOCUMENT, AgentKind.MULTIMODAL))
    harness.document.barrier = barrier
    harness.multimodal.barrier = barrier

    result = harness.graph.invoke(_request())

    assert result is not None and len(result.evidence) == 2


def test_paused_graph_resumes_from_saved_checkpoint_without_replanning() -> None:
    harness = _harness((AgentKind.DOCUMENT,), interrupt_after=("supervisor_plan",))
    request = _request()

    assert harness.graph.invoke(request) is None
    assert harness.graph.saved_state(request)["plan"].agents == (AgentKind.DOCUMENT,)
    result = harness.graph.resume(request)

    assert result is not None and result.outcome is AgentGraphOutcome.ANSWERED
    assert harness.supervisor.calls == 1


def test_deterministic_authorization_rejects_agent_scope_escalation() -> None:
    authorized = uuid4()
    unauthorized = uuid4()
    harness = _harness((AgentKind.DOCUMENT,), document_id=authorized)

    with pytest.raises(AgentGraphSecurityError, match="authorized scope"):
        harness.graph.invoke(
            _request(document_id=authorized, requested_document_ids=(unauthorized,))
        )

    assert not harness.document.calls


def test_every_node_and_agent_execution_has_an_ordered_trajectory() -> None:
    harness = _harness((AgentKind.DOCUMENT, AgentKind.MULTIMODAL))

    result = harness.graph.invoke(_request())

    assert result is not None
    assert tuple(event.ordinal for event in result.trajectory) == tuple(
        sorted(event.ordinal for event in result.trajectory)
    )
    assert {event.node for event in result.trajectory} >= {
        "authenticate_and_authorize",
        "supervisor_plan",
        "document_research",
        "multimodal_research",
        "web_research",
        "merge_evidence",
        "verification",
        "citation_validation",
        "persist_result",
    }
    assert len(harness.persister.results) == 1


def test_query_trace_covers_graph_nodes_without_tenant_or_query_data() -> None:
    """TC-15.1/15.7: graph traces are complete and contain metadata only."""

    sink = InMemorySpanSink()
    request = _request()
    harness = _harness((AgentKind.DOCUMENT, AgentKind.MULTIMODAL), tracer=Tracer(sink))

    result = harness.graph.invoke(request)

    assert result is not None
    spans = sink.spans()
    root = next(span for span in spans if span.name == "agent_graph.query")
    names = {span.name for span in spans}
    assert names >= {
        "agent_graph.authenticate_and_authorize",
        "agent_graph.supervisor_plan",
        "agent_graph.document_research",
        "agent_graph.multimodal_research",
        "agent_graph.merge_evidence",
        "agent_graph.synthesis",
        "agent_graph.verification",
        "agent_graph.citation_validation",
        "agent_graph.persist_result",
    }
    assert all(span.trace_id == root.trace_id for span in spans)
    assert root.attributes["outcome"] == "answered"
    assert root.attributes["evidence_count"] == 2
    serialized = " ".join(str(span.attributes) for span in spans)
    assert request.query not in serialized
    assert str(request.authorization.user_id) not in serialized
    assert str(request.authorization.workspace_id) not in serialized
    assert str(request.run_id) not in serialized


def test_expired_execution_deadline_stops_before_agent_work() -> None:
    harness = _harness((AgentKind.DOCUMENT,))
    nodes = AgentGraphNodes(
        AgentGraphDependencies(
            supervisor=harness.supervisor,
            document_research=harness.document,
            multimodal_research=harness.multimodal,
            web_research=harness.web,
            synthesis=harness.synthesis,
            verification=harness.verifier,
            query_rewriter=harness.rewriter,
            conversation_loader=FakeMemory(),
            persister=harness.persister,
        ),
        AgentGraphSettings(),
    )

    with pytest.raises(AgentGraphExecutionError, match="execution-time"):
        nodes.input_guard({"request": _request(), "deadline_at": 0})


def _harness(
    agents: tuple[AgentKind, ...],
    *,
    subqueries: tuple[str, ...] = ("What does the evidence say?",),
    document_id: UUID | None = None,
    interrupt_after: tuple[str, ...] = (),
    tracer: Tracer | None = None,
) -> Harness:
    supervisor = FakeSupervisor(
        SupervisorPlan(agents=agents, subqueries=subqueries, rationale="test route")
    )
    document = FakeResearch(EvidenceSource.DOCUMENT)
    multimodal = FakeResearch(EvidenceSource.VISUAL)
    web = FakeWebResearch(
        (
            ResearchEvidence(
                evidence_id=uuid4(),
                source=EvidenceSource.WEB,
                content="approved external evidence",
                relevance=0.9,
                url="https://example.com/source",
            ),
        )
    )
    synthesis = FakeSynthesis()
    verifier = FakeVerifier()
    rewriter = FakeRewriter()
    persister = FakePersister()
    graph = BoundedAgentGraph(
        AgentGraphDependencies(
            supervisor=supervisor,
            document_research=document,
            multimodal_research=multimodal,
            web_research=web,
            synthesis=synthesis,
            verification=verifier,
            query_rewriter=rewriter,
            conversation_loader=FakeMemory(),
            persister=persister,
            tracer=tracer or Tracer(),
        ),
        settings=AgentGraphSettings(),
        checkpointer=InMemorySaver(serde=checkpoint_serializer()),
        interrupt_after=interrupt_after,
    )
    return Harness(
        graph=graph,
        supervisor=supervisor,
        document=document,
        multimodal=multimodal,
        web=web,
        synthesis=synthesis,
        verifier=verifier,
        rewriter=rewriter,
        persister=persister,
    )


DEFAULT_DOCUMENT_ID = uuid4()
DEFAULT_WORKSPACE_ID = uuid4()


def _request(
    *,
    document_id: UUID = DEFAULT_DOCUMENT_ID,
    authorized_document_ids: tuple[UUID, ...] | None = None,
    requested_document_ids: tuple[UUID, ...] | None = None,
    web_enabled: bool = False,
    workspace_id: UUID = DEFAULT_WORKSPACE_ID,
) -> AgentGraphRequest:
    requested = (document_id,) if requested_document_ids is None else requested_document_ids
    authorized = (document_id,) if authorized_document_ids is None else authorized_document_ids
    return AgentGraphRequest(
        run_id=uuid4(),
        conversation_id=uuid4(),
        source_message_id=uuid4(),
        query="What does the evidence say?",
        authorization=AgentGraphAuthorization(
            user_id=uuid4(),
            workspace_id=workspace_id,
            authorized_document_ids=authorized,
            requested_document_ids=requested,
            web_research_enabled=web_enabled,
        ),
    )


def _local_evidence(
    source: EvidenceSource,
    document_id: UUID,
    *,
    relevance: float = 0.9,
    workspace_id: UUID = DEFAULT_WORKSPACE_ID,
) -> ResearchEvidence:
    return ResearchEvidence(
        evidence_id=uuid4(),
        source=source,
        content=f"{source.value} evidence",
        relevance=relevance,
        workspace_id=workspace_id,
        document_id=document_id,
    )
