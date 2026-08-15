"""Workspace isolation, persistence, and soft-deletion repository tests."""

from collections.abc import Iterator
from sqlite3 import Connection as SQLiteConnection

import pytest
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session

from packages.domain import Base, EntityNotFoundError, MessageRole, User, Workspace
from packages.storage import create_session_factory, session_scope
from packages.storage.repositories import (
    ConversationRepository,
    DocumentRepository,
    UserRepository,
    WorkspaceRepository,
)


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


def create_owner_workspace(session: Session, suffix: str) -> tuple[User, Workspace]:
    user = UserRepository(session).create(
        email=f"owner-{suffix}@example.com", display_name=f"Owner {suffix}"
    )
    workspace = WorkspaceRepository(session).create_with_owner(
        owner_user_id=user.id, name=f"Workspace {suffix}"
    )
    return user, workspace


def test_nonexistent_workspace_rejects_document(database_engine: Engine) -> None:
    """TC-3.5: a document cannot reference a workspace that does not exist."""

    session_factory = create_session_factory(database_engine)
    with session_scope(session_factory) as session:
        user = UserRepository(session).create(email="person@example.com", display_name="Person")
        missing_workspace_id = user.id
        with pytest.raises(EntityNotFoundError, match="workspace"):
            DocumentRepository(session).create(
                workspace_id=missing_workspace_id,
                created_by_user_id=user.id,
                title="Rejected",
            )


def test_records_survive_new_sessions(database_engine: Engine) -> None:
    """TC-3.7: documents and conversations survive process-session replacement."""

    session_factory = create_session_factory(database_engine)
    with session_scope(session_factory) as session:
        user, workspace = create_owner_workspace(session, "persist")
        document = DocumentRepository(session).create(
            workspace_id=workspace.id,
            created_by_user_id=user.id,
            title="Persistent document",
        )
        conversation = ConversationRepository(session).create(
            workspace_id=workspace.id,
            created_by_user_id=user.id,
            title="Persistent conversation",
        )
        ConversationRepository(session).add_message(
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content="Still here?",
        )
        ids = workspace.id, document.id, conversation.id

    with session_scope(session_factory) as session:
        workspace_id, document_id, conversation_id = ids
        assert (
            DocumentRepository(session)
            .get(workspace_id=workspace_id, document_id=document_id)
            .title
            == "Persistent document"
        )
        messages = ConversationRepository(session).list_messages(
            workspace_id=workspace_id, conversation_id=conversation_id
        )
        assert [message.content for message in messages] == ["Still here?"]


def test_soft_deleted_document_is_hidden_and_restorable(database_engine: Engine) -> None:
    """TC-3.8: normal queries hide deletion while audit lookup and restore retain it."""

    session_factory = create_session_factory(database_engine)
    with session_scope(session_factory) as session:
        user, workspace = create_owner_workspace(session, "delete")
        repository = DocumentRepository(session)
        document = repository.create(
            workspace_id=workspace.id,
            created_by_user_id=user.id,
            title="Restorable",
        )
        repository.soft_delete(workspace_id=workspace.id, document_id=document.id)
        assert repository.list(workspace.id) == []
        assert (
            repository.get(
                workspace_id=workspace.id,
                document_id=document.id,
                include_deleted=True,
            ).deleted_at
            is not None
        )
        repository.restore(workspace_id=workspace.id, document_id=document.id)
        assert [item.id for item in repository.list(workspace.id)] == [document.id]


def test_workspace_queries_never_return_another_workspace(database_engine: Engine) -> None:
    """TC-3.9: Workspace A queries expose no Workspace B documents."""

    session_factory = create_session_factory(database_engine)
    with session_scope(session_factory) as session:
        user_a, workspace_a = create_owner_workspace(session, "a")
        user_b, workspace_b = create_owner_workspace(session, "b")
        repository = DocumentRepository(session)
        document_a = repository.create(
            workspace_id=workspace_a.id, created_by_user_id=user_a.id, title="A"
        )
        document_b = repository.create(
            workspace_id=workspace_b.id, created_by_user_id=user_b.id, title="B"
        )
        assert [item.id for item in repository.list(workspace_a.id)] == [document_a.id]
        with pytest.raises(EntityNotFoundError, match="document"):
            repository.get(workspace_id=workspace_a.id, document_id=document_b.id)
