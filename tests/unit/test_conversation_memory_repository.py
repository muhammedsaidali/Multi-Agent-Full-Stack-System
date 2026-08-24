"""Phase 10 durable conversation-memory repository tests."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from sqlite3 import Connection as SQLiteConnection
from uuid import UUID

import pytest
from sqlalchemy import Engine, create_engine, event, func, select

from packages.domain import Base, EntityNotFoundError, Message, MessageRole
from packages.storage import create_session_factory, session_scope
from packages.storage.repositories import (
    ConversationMemoryRepository,
    ConversationMemorySourceError,
    ConversationRepository,
    UserRepository,
    WorkspaceRepository,
)


@dataclass(frozen=True, slots=True)
class SeededConversation:
    workspace_id: UUID
    conversation_id: UUID
    other_workspace_id: UUID
    other_conversation_id: UUID
    first_user_id: UUID
    first_assistant_id: UUID
    follow_up_id: UUID
    foreign_message_id: UUID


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


def _seed(engine: Engine) -> SeededConversation:
    with session_scope(create_session_factory(engine)) as session:
        users = UserRepository(session)
        workspaces = WorkspaceRepository(session)
        owner = users.create(email="owner@example.com", display_name="Owner")
        outsider = users.create(email="outsider@example.com", display_name="Outsider")
        workspace = workspaces.create_with_owner(owner_user_id=owner.id, name="Primary")
        other_workspace = workspaces.create_with_owner(
            owner_user_id=outsider.id,
            name="Other",
        )
        conversations = ConversationRepository(session)
        conversation = conversations.create(
            workspace_id=workspace.id,
            created_by_user_id=owner.id,
            title="Project budget",
        )
        other_conversation = conversations.create(
            workspace_id=other_workspace.id,
            created_by_user_id=outsider.id,
            title="Foreign",
        )
        first_user = conversations.add_message(
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content="What is the project budget?",
        )
        first_assistant = conversations.add_message(
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT,
            content="The project budget is 10 million dollars.",
        )
        follow_up = conversations.add_message(
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content="Who approved it?",
        )
        foreign = conversations.add_message(
            workspace_id=other_workspace.id,
            conversation_id=other_conversation.id,
            role=MessageRole.USER,
            content="Secret foreign history",
        )
        return SeededConversation(
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            other_workspace_id=other_workspace.id,
            other_conversation_id=other_conversation.id,
            first_user_id=first_user.id,
            first_assistant_id=first_assistant.id,
            follow_up_id=follow_up.id,
            foreign_message_id=foreign.id,
        )


def test_conversation_lifecycle_is_ordered_scoped_and_soft_deleted(
    database_engine: Engine,
) -> None:
    seeded = _seed(database_engine)
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        conversations = ConversationRepository(session)
        updated = conversations.update_title(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            title="  Approved budget  ",
        )
        assert updated.title == "Approved budget"
        assert [
            message.sequence_number
            for message in conversations.list_messages(
                workspace_id=seeded.workspace_id,
                conversation_id=seeded.conversation_id,
            )
        ] == [1, 2, 3]
        with pytest.raises(EntityNotFoundError):
            conversations.get(
                workspace_id=seeded.other_workspace_id,
                conversation_id=seeded.conversation_id,
            )
        conversations.soft_delete(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
        )
        assert conversations.list_for_workspace(workspace_id=seeded.workspace_id) == []
        with pytest.raises(EntityNotFoundError):
            conversations.list_messages(
                workspace_id=seeded.workspace_id,
                conversation_id=seeded.conversation_id,
            )
        assert session.scalar(select(func.count()).select_from(Message)) == 4


def test_summary_round_trip_validates_exact_conversation_sources(
    database_engine: Engine,
) -> None:
    seeded = _seed(database_engine)
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        summary = ConversationMemoryRepository(session).create_summary(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            first_sequence_number=1,
            last_sequence_number=2,
            content="The user asked about a 10 million dollar project budget.",
            token_count=12,
            source_message_ids=(seeded.first_user_id, seeded.first_assistant_id),
            model_name="memory-test-v1",
        )
        summary_id = summary.id

    with session_scope(factory) as session:
        restored = ConversationMemoryRepository(session).latest_summary(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            before_sequence_number=3,
        )
        assert restored is not None
        assert restored.id == summary_id
        assert restored.source_message_ids == [
            str(seeded.first_user_id),
            str(seeded.first_assistant_id),
        ]
        with pytest.raises(ConversationMemorySourceError, match="outside"):
            ConversationMemoryRepository(session).create_summary(
                workspace_id=seeded.workspace_id,
                conversation_id=seeded.conversation_id,
                first_sequence_number=1,
                last_sequence_number=2,
                content="Invalid mixed source",
                token_count=4,
                source_message_ids=(seeded.first_user_id, seeded.foreign_message_id),
                model_name="memory-test-v1",
            )


def test_rewrite_records_ordered_influences_and_rejects_scope_escape(
    database_engine: Engine,
) -> None:
    seeded = _seed(database_engine)
    with session_scope(create_session_factory(database_engine)) as session:
        repository = ConversationMemoryRepository(session)
        rewrite = repository.create_rewrite(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            source_message_id=seeded.follow_up_id,
            standalone_query="Who approved the 10 million dollar project budget?",
            is_new_topic=False,
            influencing_message_ids=(seeded.first_assistant_id, seeded.first_user_id),
            model_name="memory-test-v1",
        )
        assert rewrite.original_query == "Who approved it?"
        assert repository.list_influencing_message_ids(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            query_rewrite_id=rewrite.id,
        ) == (seeded.first_user_id, seeded.first_assistant_id)

        with pytest.raises(ConversationMemorySourceError, match="outside"):
            repository.create_rewrite(
                workspace_id=seeded.workspace_id,
                conversation_id=seeded.conversation_id,
                source_message_id=seeded.follow_up_id,
                standalone_query="Unsafe",
                is_new_topic=False,
                influencing_message_ids=(seeded.foreign_message_id,),
                model_name="memory-test-v1",
            )


def test_new_topic_cannot_claim_prior_influence(database_engine: Engine) -> None:
    seeded = _seed(database_engine)
    with (
        session_scope(create_session_factory(database_engine)) as session,
        pytest.raises(ConversationMemorySourceError, match="new topic"),
    ):
        ConversationMemoryRepository(session).create_rewrite(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            source_message_id=seeded.follow_up_id,
            standalone_query="What is the weather?",
            is_new_topic=True,
            influencing_message_ids=(seeded.first_user_id,),
            model_name="memory-test-v1",
        )
