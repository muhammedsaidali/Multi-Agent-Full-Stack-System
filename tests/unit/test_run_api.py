"""Agent-run, retrieval, step-order, and tenant-isolation API tests."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from sqlite3 import Connection as SQLiteConnection
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.pool import StaticPool

from apps.api.dependencies import get_database_session
from apps.api.main import create_application
from packages.agent_graph import (
    AgentGraphOutcome,
    AgentGraphResult,
    TrajectoryEvent,
    TrajectoryStatus,
)
from packages.domain import Base, MessageRole, RetrievalEvent, RetrievalEventDecision
from packages.storage import SessionFactory, create_session_factory, session_scope
from packages.storage.repositories import AgentRunRepository, ConversationRepository


@dataclass(frozen=True, slots=True)
class ApiHarness:
    client: TestClient
    session_factory: SessionFactory


@pytest.fixture
def api() -> Iterator[ApiHarness]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection: SQLiteConnection, _record: object) -> None:
        connection.create_function("char_length", 1, len)
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    application = create_application()

    def test_session() -> Iterator[object]:
        with session_scope(factory) as session:
            yield session

    application.dependency_overrides[get_database_session] = test_session
    with TestClient(application, raise_server_exceptions=False) as client:
        yield ApiHarness(client=client, session_factory=factory)
    engine.dispose()


def _identity_and_conversation(client: TestClient, email: str) -> tuple[str, UUID, UUID, UUID]:
    registered = client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "display_name": email.split("@", 1)[0],
            "password": "correct horse battery staple",
        },
    ).json()
    token = registered["access_token"]
    user_id = UUID(registered["user"]["id"])
    workspace = client.post(
        "/v1/workspaces",
        json={"name": f"{email} workspace"},
        headers=_headers(token),
    ).json()
    conversation = client.post(
        "/v1/conversations",
        json={"workspace_id": workspace["id"], "title": "Diagnostics"},
        headers=_headers(token),
    ).json()
    return token, user_id, UUID(workspace["id"]), UUID(conversation["id"])


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_run(api: ApiHarness, *, user_id: UUID, workspace_id: UUID, conversation_id: UUID) -> UUID:
    with session_scope(api.session_factory) as session:
        source = ConversationRepository(session).add_message(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            role=MessageRole.USER,
            content="Inspect this run",
        )
        result = AgentGraphResult(
            run_id=uuid4(),
            outcome=AgentGraphOutcome.INSUFFICIENT_EVIDENCE,
            answer="Not enough permitted evidence.",
            trajectory=(
                TrajectoryEvent(
                    ordinal=10,
                    node="supervisor_plan",
                    status=TrajectoryStatus.SUCCEEDED,
                    detail="planned",
                ),
                TrajectoryEvent(
                    ordinal=20,
                    node="web_research",
                    status=TrajectoryStatus.SKIPPED,
                    detail="not permitted",
                ),
            ),
            retrieval_attempts=1,
            synthesis_revisions=0,
            tool_calls=1,
        )
        AgentRunRepository(session).persist(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            source_message_id=source.id,
            graph_version="agent-graph-v1",
            result=result,
        )
        session.add(
            RetrievalEvent(
                workspace_id=workspace_id,
                requested_by_user_id=user_id,
                agent_run_id=result.run_id,
                query_text="Inspect this run",
                selected_document_ids=[],
                selected_version_ids=[],
                modalities=["text"],
                decision=RetrievalEventDecision.EMPTY,
                dense_model_version="dense-v1",
                sparse_model_version="sparse-v1",
                reranker_model_version="reranker-v1",
                dense_candidate_count=0,
                sparse_candidate_count=0,
                fused_candidate_count=0,
                reranked_candidate_count=0,
                selected_candidate_count=0,
                consumed_tokens=0,
                token_budget=100,
                min_relevance_score=0.2,
                diagnostics={"decision": "empty"},
            )
        )
        session.flush()
        return result.run_id


def test_run_steps_and_retrieval_are_ordered_and_redacted(api: ApiHarness) -> None:
    token, user_id, workspace_id, conversation_id = _identity_and_conversation(
        api.client, "runs@example.com"
    )
    run_id = _seed_run(
        api,
        user_id=user_id,
        workspace_id=workspace_id,
        conversation_id=conversation_id,
    )
    params = {"workspace_id": str(workspace_id)}
    headers = _headers(token)

    run = api.client.get(f"/v1/runs/{run_id}", params=params, headers=headers)
    assert run.status_code == 200
    assert run.json()["status"] == "succeeded"
    assert "last_error" not in run.json()

    steps = api.client.get(f"/v1/runs/{run_id}/steps", params=params, headers=headers)
    assert steps.status_code == 200
    assert [item["sequence_number"] for item in steps.json()["items"]] == [1, 2]
    assert [item["name"] for item in steps.json()["items"]] == [
        "supervisor_plan",
        "web_research",
    ]

    retrieval = api.client.get(
        f"/v1/runs/{run_id}/retrieval",
        params=params,
        headers=headers,
    )
    assert retrieval.status_code == 200
    assert retrieval.json()["total"] == 1
    assert retrieval.json()["items"][0]["decision"] == "empty"
    assert retrieval.json()["items"][0]["hits"] == []


def test_run_diagnostics_enforce_workspace_membership_and_stable_missing_ids(
    api: ApiHarness,
) -> None:
    owner_token, owner_id, workspace_id, conversation_id = _identity_and_conversation(
        api.client, "run-owner@example.com"
    )
    outsider_token, _outsider_id, outsider_workspace_id, _ = _identity_and_conversation(
        api.client, "run-outsider@example.com"
    )
    run_id = _seed_run(
        api,
        user_id=owner_id,
        workspace_id=workspace_id,
        conversation_id=conversation_id,
    )

    forbidden = api.client.get(
        f"/v1/runs/{run_id}",
        params={"workspace_id": str(workspace_id)},
        headers=_headers(outsider_token),
    )
    assert forbidden.status_code == 403
    missing = api.client.get(
        f"/v1/runs/{run_id}",
        params={"workspace_id": str(outsider_workspace_id)},
        headers=_headers(outsider_token),
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    assert owner_token


def test_openapi_documents_run_diagnostic_contracts(api: ApiHarness) -> None:
    paths = api.client.get("/openapi.json").json()["paths"]
    assert set(paths) >= {
        "/v1/runs/{run_id}",
        "/v1/runs/{run_id}/retrieval",
        "/v1/runs/{run_id}/steps",
    }
    assert paths["/v1/runs/{run_id}"]["get"]["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/AgentRunResponse"}
