"""Live PostgreSQL acceptance for restart-safe LangGraph checkpoints and trajectories."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine

from packages.agent_graph import (
    AgentGraphAuthorization,
    AgentGraphDependencies,
    AgentGraphOutcome,
    AgentGraphRequest,
    AgentKind,
    BoundedAgentGraph,
    EvidenceSource,
    ResearchEvidence,
    SupervisorPlan,
    SynthesisClaim,
    SynthesisDraft,
    VerificationDecision,
    VerificationResult,
    postgres_checkpointer,
)
from packages.agent_graph.persistence import AgentRunResultPersister
from packages.config import AgentGraphSettings, load_persistence_settings
from packages.domain import MessageRole
from packages.storage import create_database_engine, create_session_factory, session_scope
from packages.storage.repositories import (
    AgentRunRepository,
    ConversationRepository,
    UserRepository,
    WorkspaceRepository,
)

if os.getenv("RUN_AGENT_GRAPH_TESTS") != "1":
    pytest.skip(
        "set RUN_AGENT_GRAPH_TESTS=1 for live graph checkpoint tests",
        allow_module_level=True,
    )

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]


def run_alembic(*arguments: str) -> None:
    subprocess.run([sys.executable, "-m", "alembic", *arguments], cwd=ROOT, check=True)


@pytest.fixture(scope="module")
def postgres_engine() -> Iterator[Engine]:
    settings = load_persistence_settings(env_file=None)
    assert str(settings.database_url).rsplit("/", 1)[-1].endswith("_test")
    run_alembic("downgrade", "base")
    run_alembic("upgrade", "head")
    engine = create_database_engine(settings)
    yield engine
    engine.dispose()
    run_alembic("downgrade", "base")


def test_graph_resumes_after_process_restart_and_persists_trajectory(
    postgres_engine: Engine,
) -> None:
    """TC-11.12 and TC-11.14: durable checkpoint resume keeps exact ordered audit."""

    factory = create_session_factory(postgres_engine)
    with session_scope(factory) as session:
        owner = UserRepository(session).create(email="graph-live@example.com", display_name="Owner")
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=owner.id,
            name="Graph acceptance",
        )
        conversation = ConversationRepository(session).create(
            workspace_id=workspace.id,
            created_by_user_id=owner.id,
            title="Restart",
        )
        message = ConversationRepository(session).add_message(
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content="What does the durable report say?",
        )
        ids = (owner.id, workspace.id, conversation.id, message.id, uuid4())

    owner_id, workspace_id, conversation_id, message_id, document_id = ids
    request = AgentGraphRequest(
        run_id=uuid4(),
        conversation_id=conversation_id,
        source_message_id=message_id,
        query="What does the durable report say?",
        authorization=AgentGraphAuthorization(
            user_id=owner_id,
            workspace_id=workspace_id,
            authorized_document_ids=(document_id,),
            requested_document_ids=(document_id,),
        ),
    )
    settings = AgentGraphSettings()
    persistence_settings = load_persistence_settings(env_file=None)
    supervisor = Supervisor()
    with postgres_checkpointer(persistence_settings.database_url) as checkpointer:
        paused = BoundedAgentGraph(
            _dependencies(supervisor, document_id),
            settings=settings,
            checkpointer=checkpointer,
            interrupt_after=("supervisor_plan",),
        )
        assert paused.invoke(request) is None
        assert paused.saved_state(request)["plan"].agents == (AgentKind.DOCUMENT,)

    with session_scope(factory) as session:
        persister = AgentRunResultPersister(
            repository=AgentRunRepository(session),
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            source_message_id=message_id,
            graph_version=settings.agent_graph_version,
        )
        with postgres_checkpointer(persistence_settings.database_url) as checkpointer:
            resumed = BoundedAgentGraph(
                _dependencies(FailIfCalledSupervisor(), document_id, persister=persister),
                settings=settings,
                checkpointer=checkpointer,
                interrupt_after=("supervisor_plan",),
            )
            result = resumed.resume(request)

        assert result is not None and result.outcome is AgentGraphOutcome.ANSWERED
        steps = AgentRunRepository(session).list_steps(
            workspace_id=workspace_id,
            run_id=result.run_id,
        )
        assert [step.sequence_number for step in steps] == list(range(1, len(steps) + 1))
        assert [step.name for step in steps][-1] == "persist_result"
        assert supervisor.calls == 1


@dataclass
class Supervisor:
    calls: int = 0

    def plan(self, query: str, *, max_subqueries: int) -> SupervisorPlan:
        self.calls += 1
        return SupervisorPlan(
            agents=(AgentKind.DOCUMENT,),
            subqueries=(query,),
            rationale=f"one route within {max_subqueries} subqueries",
        )


class FailIfCalledSupervisor:
    def plan(self, query: str, *, max_subqueries: int) -> SupervisorPlan:
        raise AssertionError(f"checkpoint unexpectedly replanned {query!r} with {max_subqueries}")


@dataclass(frozen=True, slots=True)
class Research:
    document_id: UUID

    def research(
        self,
        queries: tuple[str, ...],
        *,
        user_id: UUID,
        workspace_id: UUID,
        permitted_document_ids: tuple[UUID, ...],
    ) -> tuple[ResearchEvidence, ...]:
        assert queries and user_id and permitted_document_ids == (self.document_id,)
        return (
            ResearchEvidence(
                evidence_id=uuid4(),
                source=EvidenceSource.DOCUMENT,
                content="The durable report says checkpoint recovery works.",
                relevance=0.95,
                workspace_id=workspace_id,
                document_id=self.document_id,
            ),
        )


class NoResearch:
    def research(
        self,
        queries: tuple[str, ...],
        *,
        user_id: UUID,
        workspace_id: UUID,
        permitted_document_ids: tuple[UUID, ...],
    ) -> tuple[ResearchEvidence, ...]:
        raise AssertionError((queries, user_id, workspace_id, permitted_document_ids))


class NoWeb:
    def research(self, queries: tuple[str, ...]) -> tuple[ResearchEvidence, ...]:
        raise AssertionError(queries)


class Synthesis:
    def synthesize(
        self,
        query: str,
        evidence: tuple[ResearchEvidence, ...],
        *,
        previous_draft: SynthesisDraft | None,
        feedback: str | None,
    ) -> SynthesisDraft:
        assert query and previous_draft is None and feedback is None
        return SynthesisDraft(
            answer="Checkpoint recovery works.",
            claims=(
                SynthesisClaim(
                    text="Checkpoint recovery works.",
                    evidence_ids=(evidence[0].evidence_id,),
                ),
            ),
        )


class Verification:
    def verify(
        self,
        draft: SynthesisDraft,
        evidence: tuple[ResearchEvidence, ...],
    ) -> VerificationResult:
        assert draft.claims and evidence
        return VerificationResult(
            decision=VerificationDecision.PASS,
            feedback="all claims are supported",
        )


class Rewrite:
    def rewrite(self, query: str, *, feedback: str) -> str:
        return f"{query} {feedback}"


class Memory:
    def load(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
    ) -> str:
        assert workspace_id and conversation_id and source_message_id
        return "bounded memory"


def _dependencies(
    supervisor: Supervisor | FailIfCalledSupervisor,
    document_id: UUID,
    *,
    persister: AgentRunResultPersister | None = None,
) -> AgentGraphDependencies:
    return AgentGraphDependencies(
        supervisor=supervisor,
        document_research=Research(document_id),
        multimodal_research=NoResearch(),
        web_research=NoWeb(),
        synthesis=Synthesis(),
        verification=Verification(),
        query_rewriter=Rewrite(),
        conversation_loader=Memory(),
        persister=persister,
    )
