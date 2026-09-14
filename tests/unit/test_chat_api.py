"""SSE chat ordering, cancellation, feedback, and tenant-isolation API tests."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass
from sqlite3 import Connection as SQLiteConnection
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from apps.api.chat_runtime import AgentGraphExecutor, ChatStopRegistry, get_chat_stop_registry
from apps.api.dependencies import (
    get_agent_graph_executor,
    get_database_session,
    get_session_factory,
)
from apps.api.main import create_application
from apps.api.routes.chat import _stream_graph_events
from packages.agent_graph import (
    AgentGraphAuthorization,
    AgentGraphOutcome,
    AgentGraphRequest,
    AgentGraphResult,
    TrajectoryEvent,
    TrajectoryStatus,
)
from packages.domain import AgentRunStatus, Base, MessageRole
from packages.storage import SessionFactory, create_session_factory, session_scope
from packages.storage.repositories import AgentRunRepository, ConversationRepository, UserRepository


@dataclass(frozen=True, slots=True)
class ApiHarness:
    client: TestClient
    session_factory: SessionFactory


class SuccessfulExecutor:
    def execute(self, request: AgentGraphRequest) -> AgentGraphResult:
        return _result(request)


class RecordingExecutor(SuccessfulExecutor):
    def __init__(self) -> None:
        self.requests: list[AgentGraphRequest] = []

    def execute(self, request: AgentGraphRequest) -> AgentGraphResult:
        self.requests.append(request)
        return super().execute(request)


class StoppingExecutor:
    def __init__(self, registry: ChatStopRegistry) -> None:
        self._registry = registry

    def execute(self, request: AgentGraphRequest) -> AgentGraphResult:
        self._registry.request_stop(request.source_message_id)
        return _result(request)


class FailingExecutor:
    def execute(self, request: AgentGraphRequest) -> AgentGraphResult:
        raise RuntimeError(f"provider secret leaked for {request.run_id}")


class SlowExecutor:
    def execute(self, request: AgentGraphRequest) -> AgentGraphResult:
        time.sleep(0.1)
        return _result(request)


@pytest.fixture
def api() -> Iterator[ApiHarness]:
    yield from _api_harness(SuccessfulExecutor())


def _api_harness(
    executor: AgentGraphExecutor,
    *,
    registry: ChatStopRegistry | None = None,
) -> Iterator[ApiHarness]:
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
    active_registry = registry or ChatStopRegistry()
    application = create_application()

    def test_session() -> Iterator[object]:
        with session_scope(factory) as session:
            yield session

    application.dependency_overrides[get_database_session] = test_session
    application.dependency_overrides[get_session_factory] = lambda: factory
    application.dependency_overrides[get_agent_graph_executor] = lambda: executor
    application.dependency_overrides[get_chat_stop_registry] = lambda: active_registry
    with TestClient(application, raise_server_exceptions=False) as client:
        yield ApiHarness(client=client, session_factory=factory)
    engine.dispose()


def _identity_and_conversation(client: TestClient, email: str) -> tuple[str, str, str]:
    registered = client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "display_name": email.split("@", 1)[0],
            "password": "correct horse battery staple",
        },
    )
    token = registered.json()["access_token"]
    headers = _headers(token)
    workspace = client.post(
        "/v1/workspaces",
        json={"name": f"{email} workspace"},
        headers=headers,
    ).json()
    conversation = client.post(
        "/v1/conversations",
        json={"workspace_id": workspace["id"], "title": "Chat"},
        headers=headers,
    ).json()
    return token, workspace["id"], conversation["id"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _stream(
    client: TestClient,
    *,
    token: str,
    workspace_id: str,
    conversation_id: str,
) -> list[tuple[str, dict[str, object]]]:
    response = client.post(
        "/v1/chat/stream",
        json={
            "workspace_id": workspace_id,
            "conversation_id": conversation_id,
            "content": "What does the evidence say?",
        },
        headers=_headers(token),
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events: list[tuple[str, dict[str, object]]] = []
    for block in response.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def test_stream_orders_graph_events_then_answer_and_persists_completion(api: ApiHarness) -> None:
    token, workspace_id, conversation_id = _identity_and_conversation(
        api.client, "stream@example.com"
    )
    events = _stream(
        api.client,
        token=token,
        workspace_id=workspace_id,
        conversation_id=conversation_id,
    )

    names = [name for name, _data in events]
    assert names == ["accepted", "agent_step", "agent_step", "answer_delta", "completed"]
    accepted = events[0][1]
    assert events[-1][1]["run_id"] == accepted["run_id"]
    assert "source_message_id" in accepted
    assert events[-2][1]["text"] == "The bounded answer is grounded."

    with session_scope(api.session_factory) as session:
        run = AgentRunRepository(session).get(
            workspace_id=UUID(workspace_id),
            run_id=UUID(str(accepted["run_id"])),
        )
        assert run.status is AgentRunStatus.SUCCEEDED
        messages = ConversationRepository(session).list_messages(
            workspace_id=UUID(workspace_id),
            conversation_id=UUID(conversation_id),
        )
        assert [message.role.value for message in messages] == ["user", "assistant"]
        assert messages[-1].id == UUID(str(events[-1][1]["message_id"]))


def test_stream_forwards_selected_cloud_model_provider() -> None:
    executor = RecordingExecutor()
    harness_iterator = _api_harness(executor)
    api = next(harness_iterator)
    try:
        token, workspace_id, conversation_id = _identity_and_conversation(
            api.client, "groq-choice@example.com"
        )
        response = api.client.post(
            "/v1/chat/stream",
            json={
                "workspace_id": workspace_id,
                "conversation_id": conversation_id,
                "content": "Use the cloud model",
                "model_provider": "groq",
            },
            headers=_headers(token),
        )

        assert response.status_code == 200
        assert executor.requests[0].model_provider == "groq"
    finally:
        harness_iterator.close()


def test_stop_signal_prevents_answer_tokens_and_keeps_cancelled_state() -> None:
    registry = ChatStopRegistry()
    harness = _api_harness(StoppingExecutor(registry), registry=registry)
    api = next(harness)
    try:
        token, workspace_id, conversation_id = _identity_and_conversation(
            api.client, "stop@example.com"
        )
        events = _stream(
            api.client,
            token=token,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        assert [name for name, _data in events] == ["accepted", "cancelled"]
        with session_scope(api.session_factory) as session:
            run = AgentRunRepository(session).get(
                workspace_id=UUID(workspace_id),
                run_id=UUID(str(events[0][1]["run_id"])),
            )
            assert run.status is AgentRunStatus.CANCELLED
    finally:
        harness.close()


def test_failure_event_redacts_provider_exception() -> None:
    harness = _api_harness(FailingExecutor())
    api = next(harness)
    try:
        token, workspace_id, conversation_id = _identity_and_conversation(
            api.client, "failure@example.com"
        )
        events = _stream(
            api.client,
            token=token,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        assert [name for name, _data in events] == ["accepted", "error"]
        assert events[-1][1]["message"] == "Agent execution failed"
        assert "secret" not in json.dumps(events)
    finally:
        harness.close()


def test_stop_endpoint_durably_cancels_the_scoped_source_message(api: ApiHarness) -> None:
    token, workspace_id, conversation_id = _identity_and_conversation(
        api.client, "stop-route@example.com"
    )
    with session_scope(api.session_factory) as session:
        message = ConversationRepository(session).add_message(
            workspace_id=UUID(workspace_id),
            conversation_id=UUID(conversation_id),
            role=MessageRole.USER,
            content="Stop this run",
        )
        run = AgentRunRepository(session).start(
            workspace_id=UUID(workspace_id),
            conversation_id=UUID(conversation_id),
            source_message_id=message.id,
            graph_version="agent-graph-v1",
            run_id=uuid4(),
        )
        identifiers = message.id, run.id

    message_id, run_id = identifiers
    stopped = api.client.post(
        f"/v1/chat/{message_id}/stop",
        json={"workspace_id": workspace_id, "conversation_id": conversation_id},
        headers=_headers(token),
    )
    assert stopped.status_code == 200
    assert stopped.json() == {
        "run_id": str(run_id),
        "source_message_id": str(message_id),
        "status": "cancelled",
    }
    with session_scope(api.session_factory) as session:
        assert (
            AgentRunRepository(session)
            .get(
                workspace_id=UUID(workspace_id),
                run_id=run_id,
            )
            .status
            is AgentRunStatus.CANCELLED
        )


@pytest.mark.anyio
async def test_disconnect_cancels_run_without_persisting_an_assistant_message(
    api: ApiHarness,
) -> None:
    token, workspace_id, conversation_id = _identity_and_conversation(
        api.client, "disconnect@example.com"
    )
    del token
    with session_scope(api.session_factory) as session:
        user = UserRepository(session).get_by_email("disconnect@example.com")
        source = ConversationRepository(session).add_message(
            workspace_id=UUID(workspace_id),
            conversation_id=UUID(conversation_id),
            role=MessageRole.USER,
            content="Disconnect this run",
        )
        run_id = uuid4()
        AgentRunRepository(session).start(
            workspace_id=UUID(workspace_id),
            conversation_id=UUID(conversation_id),
            source_message_id=source.id,
            graph_version="agent-graph-v1",
            run_id=run_id,
        )
        graph_request = AgentGraphRequest(
            run_id=run_id,
            conversation_id=UUID(conversation_id),
            source_message_id=source.id,
            query=source.content,
            authorization=AgentGraphAuthorization(
                user_id=user.id,
                workspace_id=UUID(workspace_id),
                authorized_document_ids=(),
            ),
        )

    async def receive() -> dict[str, str]:
        return {"type": "http.disconnect"}

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/v1/chat/stream",
            "headers": [],
        },
        receive,
    )
    registry = ChatStopRegistry()
    registry.register(source.id)
    events = [
        event
        async for event in _stream_graph_events(
            request=request,
            graph_request=graph_request,
            executor=SlowExecutor(),
            session_factory=api.session_factory,
            stop_registry=registry,
            graph_version="agent-graph-v1",
        )
    ]
    assert len(events) == 1
    assert "event: accepted" in events[0]
    with session_scope(api.session_factory) as session:
        run = AgentRunRepository(session).get(
            workspace_id=UUID(workspace_id),
            run_id=run_id,
        )
        assert run.status is AgentRunStatus.CANCELLED
        messages = ConversationRepository(session).list_messages(
            workspace_id=UUID(workspace_id),
            conversation_id=UUID(conversation_id),
        )
        assert [message.role for message in messages] == [MessageRole.USER]


def test_feedback_upserts_and_remains_workspace_scoped(api: ApiHarness) -> None:
    token, workspace_id, conversation_id = _identity_and_conversation(
        api.client, "feedback@example.com"
    )
    events = _stream(
        api.client,
        token=token,
        workspace_id=workspace_id,
        conversation_id=conversation_id,
    )
    message_id = events[-1][1]["message_id"]
    created = api.client.post(
        f"/v1/chat/{message_id}/feedback",
        json={"workspace_id": workspace_id, "rating": 1, "comment": "Useful"},
        headers=_headers(token),
    )
    assert created.status_code == 200
    updated = api.client.post(
        f"/v1/chat/{message_id}/feedback",
        json={"workspace_id": workspace_id, "rating": -1, "comment": "Needs detail"},
        headers=_headers(token),
    )
    assert updated.status_code == 200
    assert updated.json()["id"] == created.json()["id"]
    assert updated.json()["rating"] == -1

    outsider_token, outsider_workspace_id, _ = _identity_and_conversation(
        api.client, "outsider@example.com"
    )
    forbidden = api.client.post(
        f"/v1/chat/{message_id}/feedback",
        json={"workspace_id": workspace_id, "rating": 1},
        headers=_headers(outsider_token),
    )
    assert forbidden.status_code == 403
    missing = api.client.post(
        f"/v1/chat/{message_id}/feedback",
        json={"workspace_id": outsider_workspace_id, "rating": 1},
        headers=_headers(outsider_token),
    )
    assert missing.status_code == 404


def test_openapi_documents_stream_stop_and_feedback(api: ApiHarness) -> None:
    schema = api.client.get("/openapi.json").json()
    assert set(schema["paths"]) >= {
        "/v1/chat/stream",
        "/v1/chat/{message_id}/stop",
        "/v1/chat/{message_id}/feedback",
    }
    stream = schema["paths"]["/v1/chat/stream"]["post"]
    assert "text/event-stream" in stream["responses"]["200"]["content"]


def _result(request: AgentGraphRequest) -> AgentGraphResult:
    return AgentGraphResult(
        run_id=request.run_id,
        outcome=AgentGraphOutcome.INSUFFICIENT_EVIDENCE,
        answer="The bounded answer is grounded.",
        trajectory=(
            TrajectoryEvent(
                ordinal=1,
                node="supervisor_plan",
                status=TrajectoryStatus.SUCCEEDED,
                detail="planned",
            ),
            TrajectoryEvent(
                ordinal=2,
                node="persist_result",
                status=TrajectoryStatus.SUCCEEDED,
                detail="completed",
            ),
        ),
        retrieval_attempts=1,
        synthesis_revisions=0,
        tool_calls=1,
    )
