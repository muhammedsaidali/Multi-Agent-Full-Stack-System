"""Live PostgreSQL acceptance for concurrent tenant-isolated SSE chat."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Engine

from apps.api.chat_runtime import ChatStopRegistry, get_chat_stop_registry
from apps.api.dependencies import (
    get_agent_graph_executor,
    get_database_session,
    get_session_factory,
)
from apps.api.main import create_application
from packages.agent_graph import (
    AgentGraphOutcome,
    AgentGraphRequest,
    AgentGraphResult,
    TrajectoryEvent,
    TrajectoryStatus,
)
from packages.config import load_persistence_settings
from packages.domain import MessageRole
from packages.storage import (
    SessionFactory,
    create_database_engine,
    create_session_factory,
    session_scope,
)
from packages.storage.repositories import ConversationRepository

if os.getenv("RUN_POSTGRES_TESTS") != "1":
    pytest.skip("set RUN_POSTGRES_TESTS=1 for live API acceptance", allow_module_level=True)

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


class WorkspaceEchoExecutor:
    """Deterministic executor that makes cross-tenant leakage observable."""

    def execute(self, request: AgentGraphRequest) -> AgentGraphResult:
        return AgentGraphResult(
            run_id=request.run_id,
            outcome=AgentGraphOutcome.INSUFFICIENT_EVIDENCE,
            answer=f"workspace:{request.authorization.workspace_id}",
            trajectory=(
                TrajectoryEvent(
                    ordinal=1,
                    node="tenant_scope",
                    status=TrajectoryStatus.SUCCEEDED,
                    detail="authorized",
                ),
            ),
            retrieval_attempts=1,
            synthesis_revisions=0,
            tool_calls=1,
        )


def test_concurrent_chat_streams_remain_tenant_isolated(postgres_engine: Engine) -> None:
    factory = create_session_factory(postgres_engine)
    application = create_application()
    registry = ChatStopRegistry()

    def database_session() -> Iterator[object]:
        with session_scope(factory) as session:
            yield session

    application.dependency_overrides[get_database_session] = database_session
    application.dependency_overrides[get_session_factory] = lambda: factory
    application.dependency_overrides[get_agent_graph_executor] = WorkspaceEchoExecutor
    application.dependency_overrides[get_chat_stop_registry] = lambda: registry
    with TestClient(application, raise_server_exceptions=False) as client:
        first = _identity_and_conversation(client, "api-first@example.com")
        second = _identity_and_conversation(client, "api-second@example.com")
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = tuple(
                pool.map(
                    lambda context: _stream(client, context),
                    (first, second),
                )
            )

    for context, response in zip((first, second), responses, strict=True):
        token, workspace_id, conversation_id = context
        del token
        events = _events(response)
        assert [event for event, _data in events] == [
            "accepted",
            "agent_step",
            "answer_delta",
            "completed",
        ]
        body = "".join(str(data["text"]) for event, data in events if event == "answer_delta")
        assert body == f"workspace:{workspace_id}"
        other_workspace_id = second[1] if context == first else first[1]
        assert other_workspace_id not in response.text
        _assert_conversation(factory, workspace_id, conversation_id, body)


def _identity_and_conversation(client: TestClient, email: str) -> tuple[str, str, str]:
    registered = client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "display_name": email.split("@", 1)[0],
            "password": "correct horse battery staple",
        },
    ).json()
    token = registered["access_token"]
    workspace = client.post(
        "/v1/workspaces",
        json={"name": email},
        headers=_headers(token),
    ).json()
    conversation = client.post(
        "/v1/conversations",
        json={"workspace_id": workspace["id"], "title": "Concurrent"},
        headers=_headers(token),
    ).json()
    return token, workspace["id"], conversation["id"]


def _stream(client: TestClient, context: tuple[str, str, str]) -> Response:
    token, workspace_id, conversation_id = context
    return client.post(
        "/v1/chat/stream",
        json={
            "workspace_id": workspace_id,
            "conversation_id": conversation_id,
            "content": "Keep this tenant isolated",
        },
        headers=_headers(token),
    )


def _events(response: Response) -> list[tuple[str, dict[str, object]]]:
    assert response.status_code == 200
    events: list[tuple[str, dict[str, object]]] = []
    for block in response.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def _assert_conversation(
    factory: SessionFactory,
    workspace_id: str,
    conversation_id: str,
    expected_answer: str,
) -> None:
    with session_scope(factory) as session:
        messages = ConversationRepository(session).list_messages(
            workspace_id=UUID(workspace_id),
            conversation_id=UUID(conversation_id),
        )
        assert [message.role for message in messages] == [
            MessageRole.USER,
            MessageRole.ASSISTANT,
        ]
        assert messages[-1].content == expected_answer


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
