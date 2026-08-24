"""Live PostgreSQL acceptance for durable isolated conversation memory."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine

from packages.config import load_persistence_settings
from packages.domain import EntityNotFoundError, MessageRole
from packages.storage import create_database_engine, create_session_factory, session_scope
from packages.storage.repositories import (
    ConversationMemoryRepository,
    ConversationRepository,
    UserRepository,
    WorkspaceRepository,
)

if os.getenv("RUN_POSTGRES_TESTS") != "1":
    pytest.skip(
        "set RUN_POSTGRES_TESTS=1 for destructive dedicated-database tests",
        allow_module_level=True,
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


def test_memory_survives_restart_remains_scoped_and_obeys_deletion(
    postgres_engine: Engine,
) -> None:
    """TC-10.5 through TC-10.7: durability never weakens workspace/deletion gates."""

    factory = create_session_factory(postgres_engine)
    with session_scope(factory) as session:
        users = UserRepository(session)
        workspaces = WorkspaceRepository(session)
        owner = users.create(email="memory-owner@example.com", display_name="Owner")
        outsider = users.create(email="memory-outsider@example.com", display_name="Outsider")
        workspace = workspaces.create_with_owner(owner_user_id=owner.id, name="Memory")
        other_workspace = workspaces.create_with_owner(
            owner_user_id=outsider.id,
            name="Other",
        )
        conversations = ConversationRepository(session)
        conversation = conversations.create(
            workspace_id=workspace.id,
            created_by_user_id=owner.id,
            title="Budget approval",
        )
        first = conversations.add_message(
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content="What is the project budget?",
        )
        answer = conversations.add_message(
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
        memory = ConversationMemoryRepository(session)
        memory.create_summary(
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            first_sequence_number=1,
            last_sequence_number=2,
            content="The project budget is 10 million dollars.",
            token_count=10,
            source_message_ids=(first.id, answer.id),
            model_name="memory-acceptance-v1",
        )
        rewrite = memory.create_rewrite(
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            source_message_id=follow_up.id,
            standalone_query="Who approved the 10 million dollar project budget?",
            is_new_topic=False,
            influencing_message_ids=(first.id, answer.id),
            model_name="memory-acceptance-v1",
        )
        ids = (
            workspace.id,
            other_workspace.id,
            conversation.id,
            follow_up.id,
            rewrite.id,
            first.id,
            answer.id,
        )

    postgres_engine.dispose()
    restarted = create_database_engine(load_persistence_settings(env_file=None))
    restarted_factory = create_session_factory(restarted)
    with session_scope(restarted_factory) as session:
        (
            workspace_id,
            other_workspace_id,
            conversation_id,
            follow_up_id,
            rewrite_id,
            first_id,
            answer_id,
        ) = ids
        memory = ConversationMemoryRepository(session)
        restored = memory.get_rewrite(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            source_message_id=follow_up_id,
        )
        assert restored.id == rewrite_id
        assert restored.standalone_query == ("Who approved the 10 million dollar project budget?")
        assert memory.list_influencing_message_ids(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            query_rewrite_id=rewrite_id,
        ) == (first_id, answer_id)
        with pytest.raises(EntityNotFoundError):
            memory.get_rewrite(
                workspace_id=other_workspace_id,
                conversation_id=conversation_id,
                source_message_id=follow_up_id,
            )
        ConversationRepository(session).soft_delete(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        with pytest.raises(EntityNotFoundError):
            memory.get_rewrite(
                workspace_id=workspace_id,
                conversation_id=conversation_id,
                source_message_id=follow_up_id,
            )
    restarted.dispose()
