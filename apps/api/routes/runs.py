"""Authenticated agent-run, retrieval, and ordered-step diagnostics."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from apps.api.dependencies import get_current_user, get_database_session
from packages.domain import (
    AgentRun,
    AgentRunStatus,
    AgentStep,
    AgentStepStatus,
    RetrievalEvent,
    RetrievalEventDecision,
    RetrievalHit,
    User,
)
from packages.storage.repositories import (
    AgentRunRepository,
    RetrievalEventRepository,
    WorkspaceRepository,
)


class AgentRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True, frozen=True)

    id: UUID
    workspace_id: UUID
    conversation_id: UUID
    triggered_by_message_id: UUID | None
    status: AgentRunStatus
    graph_version: str
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AgentStepResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True, frozen=True)

    id: UUID
    sequence_number: int = Field(gt=0)
    name: str
    status: AgentStepStatus
    input_payload: dict[str, object]
    output_payload: dict[str, object] | None
    started_at: datetime | None
    completed_at: datetime | None


class AgentStepListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: UUID
    items: tuple[AgentStepResponse, ...]
    total: int = Field(ge=0)


class RetrievalHitResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True, frozen=True)

    id: UUID
    point_id: UUID
    evidence_id: UUID
    parent_id: UUID
    document_id: UUID
    document_version_id: UUID
    document_page_id: UUID | None
    modality: str
    dense_rank: int | None
    sparse_rank: int | None
    fused_rank: int = Field(gt=0)
    rerank_rank: int = Field(gt=0)
    selected_rank: int | None
    dense_score: float | None
    sparse_score: float | None
    rrf_score: float
    rerank_score: float
    selected: bool
    payload_snapshot: dict[str, object]


class RetrievalEventResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    requested_by_user_id: UUID
    decision: RetrievalEventDecision
    selected_document_ids: tuple[UUID, ...]
    selected_version_ids: tuple[UUID, ...]
    modalities: tuple[str, ...]
    dense_model_version: str
    sparse_model_version: str
    reranker_model_version: str
    dense_candidate_count: int = Field(ge=0)
    sparse_candidate_count: int = Field(ge=0)
    fused_candidate_count: int = Field(ge=0)
    reranked_candidate_count: int = Field(ge=0)
    selected_candidate_count: int = Field(ge=0)
    consumed_tokens: int = Field(ge=0)
    token_budget: int = Field(gt=0)
    min_relevance_score: float = Field(ge=0, le=1)
    diagnostics: dict[str, object]
    hits: tuple[RetrievalHitResponse, ...]
    created_at: datetime


class RetrievalEventListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: UUID
    items: tuple[RetrievalEventResponse, ...]
    total: int = Field(ge=0)


router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("/{run_id}", response_model=AgentRunResponse)
def get_run(
    run_id: UUID,
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> AgentRunResponse:
    """Return one run without exposing its internal failure text."""

    _authorize_workspace(session, workspace_id=workspace_id, user_id=user.id)
    run = AgentRunRepository(session).get(workspace_id=workspace_id, run_id=run_id)
    return _run_response(run)


@router.get("/{run_id}/steps", response_model=AgentStepListResponse)
def list_run_steps(
    run_id: UUID,
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> AgentStepListResponse:
    """Return the exact durable graph trajectory order."""

    _authorize_workspace(session, workspace_id=workspace_id, user_id=user.id)
    steps = AgentRunRepository(session).list_steps(workspace_id=workspace_id, run_id=run_id)
    items = tuple(_step_response(step) for step in steps)
    return AgentStepListResponse(run_id=run_id, items=items, total=len(items))


@router.get("/{run_id}/retrieval", response_model=RetrievalEventListResponse)
def list_run_retrieval(
    run_id: UUID,
    workspace_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_database_session)],
) -> RetrievalEventListResponse:
    """Return measured retrieval attempts and ordered candidate diagnostics."""

    _authorize_workspace(session, workspace_id=workspace_id, user_id=user.id)
    AgentRunRepository(session).get(workspace_id=workspace_id, run_id=run_id)
    repository = RetrievalEventRepository(session)
    events = repository.list_for_run(workspace_id=workspace_id, agent_run_id=run_id)
    items = tuple(
        _retrieval_response(
            event,
            repository.list_hits_for_event(
                workspace_id=workspace_id,
                retrieval_event_id=event.id,
            ),
        )
        for event in events
    )
    return RetrievalEventListResponse(run_id=run_id, items=items, total=len(items))


def _authorize_workspace(session: Session, *, workspace_id: UUID, user_id: UUID) -> None:
    WorkspaceRepository(session).get_for_user(workspace_id=workspace_id, user_id=user_id)


def _run_response(run: AgentRun) -> AgentRunResponse:
    return AgentRunResponse.model_validate(run)


def _step_response(step: AgentStep) -> AgentStepResponse:
    return AgentStepResponse.model_validate(step)


def _retrieval_response(
    event: RetrievalEvent,
    hits: list[RetrievalHit],
) -> RetrievalEventResponse:
    return RetrievalEventResponse(
        id=event.id,
        requested_by_user_id=event.requested_by_user_id,
        decision=event.decision,
        selected_document_ids=tuple(UUID(item) for item in event.selected_document_ids),
        selected_version_ids=tuple(UUID(item) for item in event.selected_version_ids),
        modalities=tuple(event.modalities),
        dense_model_version=event.dense_model_version,
        sparse_model_version=event.sparse_model_version,
        reranker_model_version=event.reranker_model_version,
        dense_candidate_count=event.dense_candidate_count,
        sparse_candidate_count=event.sparse_candidate_count,
        fused_candidate_count=event.fused_candidate_count,
        reranked_candidate_count=event.reranked_candidate_count,
        selected_candidate_count=event.selected_candidate_count,
        consumed_tokens=event.consumed_tokens,
        token_budget=event.token_budget,
        min_relevance_score=event.min_relevance_score,
        diagnostics=event.diagnostics,
        hits=tuple(RetrievalHitResponse.model_validate(hit) for hit in hits),
        created_at=event.created_at,
    )


__all__ = [
    "AgentRunResponse",
    "AgentStepListResponse",
    "AgentStepResponse",
    "RetrievalEventListResponse",
    "RetrievalEventResponse",
    "RetrievalHitResponse",
    "router",
]
