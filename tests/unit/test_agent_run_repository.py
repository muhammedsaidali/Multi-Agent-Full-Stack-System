"""Phase 11 durable, ordered, workspace-scoped trajectory persistence tests."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from sqlite3 import Connection as SQLiteConnection
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, create_engine, event, func, select

from packages.agent_graph import (
    AgentGraphOutcome,
    AgentGraphResult,
    TrajectoryEvent,
    TrajectoryStatus,
)
from packages.agent_graph.persistence import AgentRunResultPersister
from packages.domain import (
    AgentRun,
    AgentStep,
    AgentStepStatus,
    Base,
    EntityNotFoundError,
    MessageRole,
)
from packages.storage import create_session_factory, session_scope
from packages.storage.repositories import (
    AgentRunRepository,
    ConversationRepository,
    UserRepository,
    WorkspaceRepository,
)


@dataclass(frozen=True, slots=True)
class SeededRunContext:
    workspace_id: UUID
    other_workspace_id: UUID
    conversation_id: UUID
    source_message_id: UUID


@pytest.fixture
def database_engine() -> Iterator[Engine]:
    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection: SQLiteConnection, _record: object) -> None:
        connection.create_function("char_length", 1, len)
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def test_completed_run_persists_exact_order_and_statuses(database_engine: Engine) -> None:
    seeded = _seed(database_engine)
    result = _result()
    with session_scope(create_session_factory(database_engine)) as session:
        persister = AgentRunResultPersister(
            repository=AgentRunRepository(session),
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            source_message_id=seeded.source_message_id,
            graph_version="agent-graph-v1",
        )
        persister.persist(result)
        steps = AgentRunRepository(session).list_steps(
            workspace_id=seeded.workspace_id,
            run_id=result.run_id,
        )

        assert [step.sequence_number for step in steps] == [1, 2, 3]
        assert [step.name for step in steps] == ["start", "web_research", "complete"]
        assert [step.status for step in steps] == [
            AgentStepStatus.SUCCEEDED,
            AgentStepStatus.SKIPPED,
            AgentStepStatus.SUCCEEDED,
        ]
        assert steps[1].input_payload["ordinal"] == 20


def test_run_persistence_is_idempotent_and_workspace_scoped(database_engine: Engine) -> None:
    seeded = _seed(database_engine)
    result = _result()
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        repository = AgentRunRepository(session)
        first = repository.persist(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            source_message_id=seeded.source_message_id,
            graph_version="agent-graph-v1",
            result=result,
        )
        second = repository.persist(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            source_message_id=seeded.source_message_id,
            graph_version="agent-graph-v1",
            result=result,
        )
        assert first.id == second.id
        assert session.scalar(select(func.count()).select_from(AgentRun)) == 1
        assert session.scalar(select(func.count()).select_from(AgentStep)) == 3
        with pytest.raises(EntityNotFoundError):
            repository.get(workspace_id=seeded.other_workspace_id, run_id=result.run_id)


def _seed(engine: Engine) -> SeededRunContext:
    with session_scope(create_session_factory(engine)) as session:
        users = UserRepository(session)
        owner = users.create(email="graph-owner@example.com", display_name="Owner")
        outsider = users.create(email="graph-outsider@example.com", display_name="Outsider")
        workspaces = WorkspaceRepository(session)
        workspace = workspaces.create_with_owner(owner_user_id=owner.id, name="Graph")
        other_workspace = workspaces.create_with_owner(
            owner_user_id=outsider.id,
            name="Other",
        )
        conversations = ConversationRepository(session)
        conversation = conversations.create(
            workspace_id=workspace.id,
            created_by_user_id=owner.id,
            title="Graph run",
        )
        message = conversations.add_message(
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content="What does the report say?",
        )
        return SeededRunContext(
            workspace_id=workspace.id,
            other_workspace_id=other_workspace.id,
            conversation_id=conversation.id,
            source_message_id=message.id,
        )


def _result() -> AgentGraphResult:
    return AgentGraphResult(
        run_id=uuid4(),
        outcome=AgentGraphOutcome.INSUFFICIENT_EVIDENCE,
        answer="Not enough permitted evidence.",
        trajectory=(
            TrajectoryEvent(
                ordinal=10,
                node="start",
                status=TrajectoryStatus.SUCCEEDED,
                detail="completed",
            ),
            TrajectoryEvent(
                ordinal=20,
                node="web_research",
                status=TrajectoryStatus.SKIPPED,
                detail="not permitted",
            ),
            TrajectoryEvent(
                ordinal=30,
                node="complete",
                status=TrajectoryStatus.SUCCEEDED,
                detail="completed",
            ),
        ),
        retrieval_attempts=2,
        synthesis_revisions=0,
        tool_calls=3,
    )
