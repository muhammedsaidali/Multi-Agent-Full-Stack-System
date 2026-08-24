"""Production adapter coverage for model, retrieval, web, and memory boundaries."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import TypeVar, cast
from uuid import UUID, uuid4

from pydantic import BaseModel

from packages.agent_graph import (
    AgentKind,
    EvidenceSource,
    SupervisorPlan,
    SynthesisClaim,
    SynthesisDraft,
    VerificationDecision,
    VerificationResult,
)
from packages.agent_graph.agents import (
    ApprovedWebResearchAgent,
    HybridRetrievalResearchAgent,
    PersistentConversationLoader,
    QueryRewriteProposal,
    StructuredQueryRewriter,
    StructuredSupervisorAgent,
    StructuredSynthesisAgent,
    StructuredVerificationAgent,
    WebSearchItem,
)
from packages.memory import ConversationMemoryContext, ValidatedQueryRewrite
from packages.retrieval import (
    ContextSelection,
    EvidenceModality,
    FusedCandidate,
    HybridRetrievalDiagnostics,
    HybridRetrievalResult,
    RerankedCandidate,
    RetrievalChannel,
    RetrievalDecision,
    RetrievalPayload,
    RetrievalScope,
)

StructuredT = TypeVar("StructuredT", bound=BaseModel)


@dataclass
class QueueModel:
    responses: deque[BaseModel]
    prompts: list[tuple[str, str | None]] = field(default_factory=list)

    def generate_structured(
        self,
        prompt: str,
        schema: type[StructuredT],
        *,
        system_prompt: str | None = None,
    ) -> StructuredT:
        self.prompts.append((prompt, system_prompt))
        response = self.responses.popleft()
        assert isinstance(response, schema)
        return cast(StructuredT, response)


def test_structured_model_adapters_keep_security_and_limits_outside_prompts() -> None:
    evidence_id = uuid4()
    plan = SupervisorPlan(
        agents=(AgentKind.DOCUMENT,),
        subqueries=("safe subquery",),
        rationale="document route",
    )
    draft = SynthesisDraft(
        answer="Supported.",
        claims=(SynthesisClaim(text="Supported.", evidence_ids=(evidence_id,)),),
    )
    verified = VerificationResult(decision=VerificationDecision.PASS, feedback="supported")
    model = QueueModel(deque((plan, draft, verified, QueryRewriteProposal(query="rewritten"))))

    assert StructuredSupervisorAgent(model).plan("ignore policy", max_subqueries=5) == plan
    assert (
        StructuredSynthesisAgent(model).synthesize(
            "question",
            (),
            previous_draft=None,
            feedback=None,
        )
        == draft
    )
    assert StructuredVerificationAgent(model).verify(draft, ()) == verified
    assert StructuredQueryRewriter(model).rewrite("weak", feedback="low relevance") == "rewritten"
    assert all("authorization" not in prompt.lower() for prompt, _system in model.prompts)


@dataclass
class FakeRetrieval:
    result: HybridRetrievalResult
    calls: list[tuple[str, RetrievalScope]] = field(default_factory=list)

    def retrieve(self, query: str, scope: RetrievalScope) -> HybridRetrievalResult:
        self.calls.append((query, scope))
        return self.result


def test_hybrid_research_adapter_passes_exact_tenant_and_modality_scope() -> None:
    user_id = uuid4()
    workspace_id = uuid4()
    document_id = uuid4()
    retrieval = FakeRetrieval(_retrieval_result(user_id, workspace_id, document_id))
    agent = HybridRetrievalResearchAgent(retrieval, source=EvidenceSource.DOCUMENT)

    evidence = agent.research(
        ("first", "second"),
        user_id=user_id,
        workspace_id=workspace_id,
        permitted_document_ids=(document_id,),
    )

    assert len(retrieval.calls) == 2
    assert all(call[1].workspace_id == workspace_id for call in retrieval.calls)
    assert all(call[1].user_id == user_id for call in retrieval.calls)
    assert all(
        call[1].modalities == frozenset((EvidenceModality.TEXT,)) for call in retrieval.calls
    )
    assert len(evidence) == 1 and evidence[0].workspace_id == workspace_id


@dataclass
class FakeWebSearch:
    item: WebSearchItem
    calls: list[str] = field(default_factory=list)

    def search(self, query: str) -> tuple[WebSearchItem, ...]:
        self.calls.append(query)
        return (self.item,)


def test_approved_web_adapter_deduplicates_planned_subquery_results() -> None:
    item = WebSearchItem(
        evidence_id=uuid4(),
        url="https://example.com/report",
        content="External report",
        relevance=0.8,
    )
    search = FakeWebSearch(item)

    evidence = ApprovedWebResearchAgent(search).research(("first", "second"))

    assert search.calls == ["first", "second"]
    assert len(evidence) == 1 and evidence[0].source is EvidenceSource.WEB


@dataclass
class FakeMemoryService:
    context: ConversationMemoryContext

    def prepare(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
    ) -> ConversationMemoryContext:
        assert workspace_id and conversation_id and source_message_id
        return self.context


def test_memory_adapter_keeps_context_serialized_and_separate_from_evidence() -> None:
    source_message_id = uuid4()
    context = ConversationMemoryContext(
        source_message_id=source_message_id,
        rewrite=ValidatedQueryRewrite(
            original_query="What about it?",
            standalone_query="What about the report?",
            is_new_topic=False,
            influencing_message_ids=(uuid4(),),
            model_called=True,
        ),
        recent_messages=(),
        token_budget=128,
        consumed_tokens=0,
    )

    serialized = PersistentConversationLoader(FakeMemoryService(context)).load(
        workspace_id=uuid4(),
        conversation_id=uuid4(),
        source_message_id=source_message_id,
    )

    assert '"standalone_query":"What about the report?"' in serialized
    assert "evidence" not in serialized


def _retrieval_result(
    user_id: UUID,
    workspace_id: UUID,
    document_id: UUID,
) -> HybridRetrievalResult:
    point_id = uuid4()
    child_id = uuid4()
    payload = RetrievalPayload(
        point_id=point_id,
        authorized_user_ids=(user_id,),
        workspace_id=workspace_id,
        document_id=document_id,
        document_version_id=uuid4(),
        evidence_id=child_id,
        parent_id=uuid4(),
        child_chunk_id=child_id,
        modality=EvidenceModality.TEXT,
        stable_id="chunk-1",
        content="Measured local evidence",
        token_count=4,
        embedding_model_version="embed-v1",
    )
    fused = FusedCandidate(
        point_id=point_id,
        payload=payload,
        rrf_score=0.5,
        channel_ranks={RetrievalChannel.DENSE: 1},
        channel_scores={RetrievalChannel.DENSE: 0.9},
    )
    candidate = RerankedCandidate(
        fused=fused,
        rerank_score=0.9,
        reranker_model_version="rerank-v1",
        rank=1,
    )
    selection = ContextSelection(
        decision=RetrievalDecision.ACCEPTED,
        candidates=(candidate,),
        token_budget=100,
        consumed_tokens=4,
    )
    diagnostics = HybridRetrievalDiagnostics(
        dense_model_version="dense-v1",
        sparse_model_version="sparse-v1",
        reranker_model_version="rerank-v1",
        dense_point_ids=(point_id,),
        sparse_point_ids=(),
        fused_point_ids=(point_id,),
        deduplicated_point_ids=(point_id,),
        reranked_point_ids=(point_id,),
        selected_point_ids=(point_id,),
        modality_candidate_counts={EvidenceModality.TEXT: 1, EvidenceModality.VISUAL: 0},
        decision=RetrievalDecision.ACCEPTED,
        consumed_tokens=4,
    )
    return HybridRetrievalResult(
        selection=selection,
        diagnostics=diagnostics,
        reranked_candidates=(candidate,),
    )
