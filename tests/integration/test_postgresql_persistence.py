"""Live PostgreSQL acceptance tests for all Phase 03 cases."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Engine, func, inspect, select
from sqlalchemy.exc import IntegrityError

from packages.config import load_persistence_settings
from packages.domain import Base, Document, EntityNotFoundError, MessageRole, User, Workspace
from packages.storage import create_database_engine, create_session_factory, session_scope
from packages.storage.repositories import (
    ConversationRepository,
    DocumentRepository,
    UserRepository,
    WorkspaceRepository,
)

if os.getenv("RUN_POSTGRES_TESTS") != "1":
    pytest.skip(
        "set RUN_POSTGRES_TESTS=1 for destructive dedicated-database tests", allow_module_level=True
    )

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]


def run_alembic(*arguments: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=ROOT,
        check=True,
    )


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


def test_fresh_migration_has_all_tables_and_rolls_back_transactions(
    postgres_engine: Engine,
) -> None:
    """TC-3.1 and TC-3.6: schema is complete and failed units leave no rows."""

    assert set(Base.metadata.tables) <= set(inspect(postgres_engine).get_table_names())
    session_factory = create_session_factory(postgres_engine)
    with pytest.raises(RuntimeError, match="forced"), session_scope(session_factory) as session:
        user = UserRepository(session).create(email="rollback@example.com", display_name="Rollback")
        WorkspaceRepository(session).create_with_owner(owner_user_id=user.id, name="Rollback")
        raise RuntimeError("forced")
    with session_scope(session_factory) as session:
        assert session.scalar(select(func.count()).select_from(User)) == 0
        assert session.scalar(select(func.count()).select_from(Workspace)) == 0


def test_foreign_keys_restart_soft_delete_and_workspace_isolation(
    postgres_engine: Engine,
) -> None:
    """TC-3.3 through TC-3.9: durable records remain tenant-safe and restorable."""

    session_factory = create_session_factory(postgres_engine)
    with pytest.raises(IntegrityError), session_scope(session_factory) as session:
        session.add(
            Document(
                workspace_id=uuid4(),
                created_by_user_id=uuid4(),
                title="Invalid foreign keys",
            )
        )
        session.flush()

    with session_scope(session_factory) as session:
        users = UserRepository(session)
        workspaces = WorkspaceRepository(session)
        user_a = users.create(email="a@example.com", display_name="A")
        user_b = users.create(email="b@example.com", display_name="B")
        workspace_a = workspaces.create_with_owner(owner_user_id=user_a.id, name="A")
        workspace_b = workspaces.create_with_owner(owner_user_id=user_b.id, name="B")
        documents = DocumentRepository(session)
        document_a = documents.create(
            workspace_id=workspace_a.id, created_by_user_id=user_a.id, title="A"
        )
        document_b = documents.create(
            workspace_id=workspace_b.id, created_by_user_id=user_b.id, title="B"
        )
        conversation = ConversationRepository(session).create(
            workspace_id=workspace_a.id,
            created_by_user_id=user_a.id,
            title="Persistent",
        )
        ConversationRepository(session).add_message(
            workspace_id=workspace_a.id,
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content="persist",
        )
        ids = workspace_a.id, document_a.id, document_b.id, conversation.id

    postgres_engine.dispose()
    restarted_engine = create_database_engine(load_persistence_settings(env_file=None))
    restarted_factory = create_session_factory(restarted_engine)
    with session_scope(restarted_factory) as session:
        workspace_id, document_a_id, document_b_id, conversation_id = ids
        documents = DocumentRepository(session)
        assert [item.id for item in documents.list(workspace_id)] == [document_a_id]
        with pytest.raises(EntityNotFoundError):
            documents.get(workspace_id=workspace_id, document_id=document_b_id)
        documents.soft_delete(workspace_id=workspace_id, document_id=document_a_id)
        assert documents.list(workspace_id) == []
        documents.restore(workspace_id=workspace_id, document_id=document_a_id)
        assert documents.list(workspace_id)[0].id == document_a_id
        assert (
            ConversationRepository(session)
            .list_messages(workspace_id=workspace_id, conversation_id=conversation_id)[0]
            .content
            == "persist"
        )
    restarted_engine.dispose()
