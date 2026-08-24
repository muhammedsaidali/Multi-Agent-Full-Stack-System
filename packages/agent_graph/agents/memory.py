"""Adapter from persistent Phase 10 memory to graph-safe serialized context."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from packages.memory import ConversationMemoryContext


class MemoryService(Protocol):
    """Conversation-memory operation required by the graph."""

    def prepare(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
    ) -> ConversationMemoryContext: ...


class PersistentConversationLoader:
    """Serialize already-bounded memory without mixing it into document evidence."""

    def __init__(self, service: MemoryService) -> None:
        self._service = service

    def load(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_message_id: UUID,
    ) -> str:
        context = self._service.prepare(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            source_message_id=source_message_id,
        )
        return context.model_dump_json()
