"""Authenticated SSE chat, cooperative stop, and answer-feedback endpoints."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator
from sqlalchemy.orm import Session

from apps.api.chat_runtime import (
    AgentGraphExecutor,
    ChatStopRegistry,
    get_chat_stop_registry,
)
from apps.api.dependencies import (
    get_agent_graph_executor,
    get_current_user,
    get_database_session,
    get_session_factory,
)
from packages.agent_graph import AgentGraphAuthorization, AgentGraphRequest, AgentGraphResult
from packages.config import load_agent_graph_settings
from packages.domain import AgentRunStatus, Feedback, MessageRole, User, WorkspaceRole
from packages.storage import SessionFactory, session_scope
from packages.storage.repositories import (
    AgentRunRepository,
    AuditEventRepository,
    ConversationRepository,
    DocumentRepository,
    FeedbackRepository,
    WorkspaceRepository,
)

ChatText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=50_000),
]
FeedbackComment = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=4_000),
]


class ChatStreamRequest(BaseModel):
    """One authenticated conversation turn and its optional document selection."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: UUID
    conversation_id: UUID
    content: ChatText
    document_ids: tuple[UUID, ...] = ()
    web_research_enabled: bool = False
    model_provider: Literal["ollama", "groq"] = "ollama"

    @model_validator(mode="after")
    def require_unique_documents(self) -> ChatStreamRequest:
        if len(set(self.document_ids)) != len(self.document_ids):
            raise ValueError("document identifiers must be unique")
        return self


class StopChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: UUID
    conversation_id: UUID


class StopChatResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: UUID
    source_message_id: UUID
    status: AgentRunStatus


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: UUID
    rating: Literal[-1, 1]
    comment: FeedbackComment | None = None


class FeedbackResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True, frozen=True)

    id: UUID
    workspace_id: UUID
    message_id: UUID
    user_id: UUID
    rating: Literal[-1, 1]
    comment: str | None
    created_at: datetime
    updated_at: datetime


router = APIRouter(prefix="/chat", tags=["chat"])


@router.post(
    "/stream",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Ordered graph and answer events",
            "content": {"text/event-stream": {}},
        }
    },
)
def stream_chat(
    payload: ChatStreamRequest,
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
    session_factory: Annotated[SessionFactory, Depends(get_session_factory)],
    executor: Annotated[AgentGraphExecutor, Depends(get_agent_graph_executor)],
    stop_registry: Annotated[ChatStopRegistry, Depends(get_chat_stop_registry)],
) -> StreamingResponse:
    """Persist a user turn, then stream a real bounded graph execution."""

    WorkspaceRepository(session).require_role(
        workspace_id=payload.workspace_id,
        user_id=user.id,
        minimum_role=WorkspaceRole.MEMBER,
    )
    conversations = ConversationRepository(session)
    conversations.get(
        workspace_id=payload.workspace_id,
        conversation_id=payload.conversation_id,
    )
    documents = DocumentRepository(session)
    authorized_document_ids = tuple(
        document.id for document in documents.list(payload.workspace_id)
    )
    for document_id in payload.document_ids:
        documents.get(workspace_id=payload.workspace_id, document_id=document_id)
    source = conversations.add_message(
        workspace_id=payload.workspace_id,
        conversation_id=payload.conversation_id,
        role=MessageRole.USER,
        content=payload.content,
    )
    run_id = uuid4()
    graph_settings = load_agent_graph_settings()
    AgentRunRepository(session).start(
        workspace_id=payload.workspace_id,
        conversation_id=payload.conversation_id,
        source_message_id=source.id,
        graph_version=graph_settings.agent_graph_version,
        run_id=run_id,
    )
    graph_request = AgentGraphRequest(
        run_id=run_id,
        conversation_id=payload.conversation_id,
        source_message_id=source.id,
        query=payload.content,
        model_provider=payload.model_provider,
        authorization=AgentGraphAuthorization(
            user_id=user.id,
            workspace_id=payload.workspace_id,
            authorized_document_ids=authorized_document_ids,
            requested_document_ids=payload.document_ids,
            web_research_enabled=payload.web_research_enabled,
        ),
    )
    stop_registry.register(source.id)
    session.commit()
    return StreamingResponse(
        _stream_graph_events(
            request=request,
            graph_request=graph_request,
            executor=executor,
            session_factory=session_factory,
            stop_registry=stop_registry,
            graph_version=graph_settings.agent_graph_version,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{message_id}/stop", response_model=StopChatResponse)
def stop_chat(
    message_id: UUID,
    payload: StopChatRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
    stop_registry: Annotated[ChatStopRegistry, Depends(get_chat_stop_registry)],
) -> StopChatResponse:
    """Persist cancellation before signalling the active stream."""

    WorkspaceRepository(session).require_role(
        workspace_id=payload.workspace_id,
        user_id=user.id,
        minimum_role=WorkspaceRole.MEMBER,
    )
    run = AgentRunRepository(session).cancel_by_source_message(
        workspace_id=payload.workspace_id,
        conversation_id=payload.conversation_id,
        source_message_id=message_id,
    )
    stop_registry.request_stop(message_id)
    AuditEventRepository(session).record(
        workspace_id=payload.workspace_id,
        actor_user_id=user.id,
        action="chat.stop",
        resource_type="agent_run",
        resource_id=run.id,
        outcome="success",
        details={"source_message_id": message_id},
    )
    return StopChatResponse(
        run_id=run.id,
        source_message_id=message_id,
        status=run.status,
    )


@router.post("/{message_id}/feedback", response_model=FeedbackResponse)
def submit_feedback(
    message_id: UUID,
    payload: FeedbackRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> FeedbackResponse:
    """Create or update the current member's feedback for an answer."""

    WorkspaceRepository(session).require_role(
        workspace_id=payload.workspace_id,
        user_id=user.id,
        minimum_role=WorkspaceRole.MEMBER,
    )
    feedback = FeedbackRepository(session).upsert(
        workspace_id=payload.workspace_id,
        message_id=message_id,
        user_id=user.id,
        rating=payload.rating,
        comment=payload.comment,
    )
    return _feedback_response(feedback)


async def _stream_graph_events(
    *,
    request: Request,
    graph_request: AgentGraphRequest,
    executor: AgentGraphExecutor,
    session_factory: SessionFactory,
    stop_registry: ChatStopRegistry,
    graph_version: str,
) -> AsyncIterator[str]:
    sequence = 1
    terminal = False
    task: asyncio.Task[AgentGraphResult] | None = None
    yield _sse(
        sequence,
        "accepted",
        {
            "run_id": graph_request.run_id,
            "source_message_id": graph_request.source_message_id,
        },
    )
    sequence += 1
    try:
        task = asyncio.create_task(asyncio.to_thread(executor.execute, graph_request))
        while not task.done():
            if await request.is_disconnected():
                _cancel_run(session_factory, graph_request)
                stop_registry.request_stop(graph_request.source_message_id)
                terminal = True
                return
            if stop_registry.is_stopped(graph_request.source_message_id):
                _cancel_run(session_factory, graph_request)
                yield _sse(sequence, "cancelled", {"run_id": graph_request.run_id})
                terminal = True
                return
            await asyncio.sleep(0.05)
        result = await task
        for event in result.trajectory:
            if await request.is_disconnected() or stop_registry.is_stopped(
                graph_request.source_message_id
            ):
                _cancel_run(session_factory, graph_request)
                yield _sse(sequence, "cancelled", {"run_id": graph_request.run_id})
                terminal = True
                return
            yield _sse(
                sequence,
                "agent_step",
                {
                    "run_id": result.run_id,
                    "ordinal": event.ordinal,
                    "node": event.node,
                    "status": event.status,
                    "detail": event.detail,
                },
            )
            sequence += 1
            await asyncio.sleep(0)
        for chunk in _answer_chunks(result.answer):
            if await request.is_disconnected() or stop_registry.is_stopped(
                graph_request.source_message_id
            ):
                _cancel_run(session_factory, graph_request)
                yield _sse(sequence, "cancelled", {"run_id": graph_request.run_id})
                terminal = True
                return
            yield _sse(sequence, "answer_delta", {"run_id": result.run_id, "text": chunk})
            sequence += 1
            await asyncio.sleep(0)
        with session_scope(session_factory) as session:
            AgentRunRepository(session).persist(
                workspace_id=graph_request.authorization.workspace_id,
                conversation_id=graph_request.conversation_id,
                source_message_id=graph_request.source_message_id,
                graph_version=graph_version,
                result=result,
            )
            answer = ConversationRepository(session).add_message(
                workspace_id=graph_request.authorization.workspace_id,
                conversation_id=graph_request.conversation_id,
                role=MessageRole.ASSISTANT,
                content=result.answer,
                model_name=graph_request.model_provider,
            )
        yield _sse(
            sequence,
            "completed",
            {
                "run_id": result.run_id,
                "message_id": answer.id,
                "outcome": result.outcome,
            },
        )
        terminal = True
    except asyncio.CancelledError:
        _cancel_run(session_factory, graph_request)
        terminal = True
        raise
    except Exception:
        with session_scope(session_factory) as session:
            AgentRunRepository(session).fail(
                workspace_id=graph_request.authorization.workspace_id,
                run_id=graph_request.run_id,
            )
        yield _sse(
            sequence,
            "error",
            {"run_id": graph_request.run_id, "message": "Agent execution failed"},
        )
        terminal = True
    finally:
        if task is not None and not task.done():
            task.cancel()
        if not terminal:
            _cancel_run(session_factory, graph_request)
        stop_registry.discard(graph_request.source_message_id)


def _cancel_run(session_factory: SessionFactory, request: AgentGraphRequest) -> None:
    with session_scope(session_factory) as session:
        AgentRunRepository(session).cancel_by_source_message(
            workspace_id=request.authorization.workspace_id,
            conversation_id=request.conversation_id,
            source_message_id=request.source_message_id,
        )


def _answer_chunks(answer: str, *, size: int = 96) -> tuple[str, ...]:
    return tuple(answer[index : index + size] for index in range(0, len(answer), size))


def _sse(sequence: int, event: str, data: dict[str, object]) -> str:
    encoded = json.dumps(jsonable_encoder(data), ensure_ascii=True, separators=(",", ":"))
    return f"id: {sequence}\nevent: {event}\ndata: {encoded}\n\n"


def _feedback_response(feedback: Feedback) -> FeedbackResponse:
    return FeedbackResponse.model_validate(feedback)


__all__ = [
    "ChatStreamRequest",
    "FeedbackRequest",
    "FeedbackResponse",
    "StopChatRequest",
    "StopChatResponse",
    "router",
]
