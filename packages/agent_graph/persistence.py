"""Deterministic adapter from a completed graph result to relational storage."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from packages.agent_graph.contracts import AgentGraphResult
from packages.storage.repositories.agent_runs import AgentRunRepository


@dataclass(frozen=True, slots=True)
class AgentRunResultPersister:
    """Bind immutable tenant/run context before any agent executes."""

    repository: AgentRunRepository
    workspace_id: UUID
    conversation_id: UUID
    source_message_id: UUID
    graph_version: str

    def persist(self, result: object) -> None:
        """Reject untyped results and persist one workspace-scoped trajectory."""

        if not isinstance(result, AgentGraphResult):
            raise TypeError("agent-run persistence requires an AgentGraphResult")
        self.repository.persist(
            workspace_id=self.workspace_id,
            conversation_id=self.conversation_id,
            source_message_id=self.source_message_id,
            graph_version=self.graph_version,
            result=result,
        )
