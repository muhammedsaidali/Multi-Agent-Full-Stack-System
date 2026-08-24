"""Workspace-scoped persistence for completed graph runs and ordered trajectories."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.domain import (
    AgentRun,
    AgentRunStatus,
    AgentStep,
    AgentStepStatus,
    EntityNotFoundError,
    Message,
)
from packages.storage.repositories.conversations import ConversationRepository

if TYPE_CHECKING:
    from packages.agent_graph.contracts import AgentGraphResult, TrajectoryStatus


class AgentRunRepository:
    """Persist graph lifecycles and diagnostics through their owning workspace."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def persist(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
        graph_version: str,
        result: AgentGraphResult,
    ) -> AgentRun:
        """Insert one idempotent run and its complete ordered trajectory."""

        existing = self._session.scalar(
            select(AgentRun).where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.id == result.run_id,
            )
        )
        if existing is not None and existing.status in (
            AgentRunStatus.SUCCEEDED,
            AgentRunStatus.CANCELLED,
        ):
            return existing
        now = datetime.now(UTC)
        if existing is None:
            run = self.start(
                workspace_id=workspace_id,
                conversation_id=conversation_id,
                source_message_id=source_message_id,
                graph_version=graph_version,
                run_id=result.run_id,
            )
        else:
            run = existing
        run.status = AgentRunStatus.SUCCEEDED
        run.completed_at = now
        run.last_error = None
        steps = tuple(
            AgentStep(
                workspace_id=workspace_id,
                agent_run_id=run.id,
                sequence_number=sequence_number,
                name=event.node,
                status=_step_status(event.status),
                input_payload={
                    "ordinal": event.ordinal,
                    "retrieval_attempt": event.retrieval_attempt,
                    "synthesis_revision": event.synthesis_revision,
                },
                output_payload={"detail": event.detail},
                started_at=now,
                completed_at=now,
                last_error=(event.detail if event.status.value == "failed" else None),
            )
            for sequence_number, event in enumerate(result.trajectory, start=1)
        )
        self._session.add_all(steps)
        self._session.flush()
        return run

    def start(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
        graph_version: str,
        run_id: UUID,
    ) -> AgentRun:
        """Create one running graph record before provider work begins."""

        existing = self._session.scalar(
            select(AgentRun).where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.id == run_id,
            )
        )
        if existing is not None:
            return existing
        ConversationRepository(self._session).get(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        source = self._session.scalar(
            select(Message).where(
                Message.workspace_id == workspace_id,
                Message.conversation_id == conversation_id,
                Message.id == source_message_id,
            )
        )
        if source is None:
            raise EntityNotFoundError("message")
        normalized_version = graph_version.strip()
        if not normalized_version:
            raise ValueError("graph version must not be empty")
        run = AgentRun(
            id=run_id,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            triggered_by_message_id=source_message_id,
            status=AgentRunStatus.RUNNING,
            graph_version=normalized_version,
            started_at=datetime.now(UTC),
        )
        self._session.add(run)
        self._session.flush()
        return run

    def find_by_source_message(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
    ) -> AgentRun:
        """Return the run triggered by one scoped user message."""

        run = self._session.scalar(
            select(AgentRun).where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.conversation_id == conversation_id,
                AgentRun.triggered_by_message_id == source_message_id,
            )
        )
        if run is None:
            raise EntityNotFoundError("agent run")
        return run

    def cancel_by_source_message(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
    ) -> AgentRun:
        """Make cancellation authoritative before signalling in-process work."""

        run = self.find_by_source_message(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            source_message_id=source_message_id,
        )
        if run.status in (AgentRunStatus.PENDING, AgentRunStatus.RUNNING):
            run.status = AgentRunStatus.CANCELLED
            run.completed_at = datetime.now(UTC)
            run.last_error = None
            self._session.flush()
        return run

    def fail(self, *, workspace_id: UUID, run_id: UUID) -> AgentRun:
        """Record a redacted terminal failure unless cancellation already won."""

        run = self.get(workspace_id=workspace_id, run_id=run_id)
        if run.status is AgentRunStatus.CANCELLED:
            return run
        run.status = AgentRunStatus.FAILED
        run.completed_at = datetime.now(UTC)
        run.last_error = "Agent execution failed"
        self._session.flush()
        return run

    def get(self, *, workspace_id: UUID, run_id: UUID) -> AgentRun:
        """Return one run only through its owning workspace."""

        run = self._session.scalar(
            select(AgentRun).where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.id == run_id,
            )
        )
        if run is None:
            raise EntityNotFoundError("agent run")
        return run

    def list_steps(self, *, workspace_id: UUID, run_id: UUID) -> list[AgentStep]:
        """Return the exact durable execution order for a scoped run."""

        self.get(workspace_id=workspace_id, run_id=run_id)
        return list(
            self._session.scalars(
                select(AgentStep)
                .where(
                    AgentStep.workspace_id == workspace_id,
                    AgentStep.agent_run_id == run_id,
                )
                .order_by(AgentStep.sequence_number)
            )
        )


def _step_status(status: TrajectoryStatus) -> AgentStepStatus:
    if status.value == "failed":
        return AgentStepStatus.FAILED
    if status.value == "skipped":
        return AgentStepStatus.SKIPPED
    return AgentStepStatus.SUCCEEDED
