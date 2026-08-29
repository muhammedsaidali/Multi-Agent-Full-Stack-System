"""TC-3.3, TC-3.4, and TC-3.6 repository verification."""

from collections.abc import Iterator
from sqlite3 import Connection as SQLiteConnection

import pytest
from sqlalchemy import Engine, create_engine, event, func, select

from packages.domain import (
    Base,
    User,
    Workspace,
    WorkspaceAccessError,
    WorkspaceMember,
    WorkspaceRole,
)
from packages.storage import create_session_factory, session_scope
from packages.storage.repositories import UserRepository, WorkspaceRepository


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


def test_user_round_trip_preserves_normalized_values(database_engine: Engine) -> None:
    """TC-3.3: create and retrieve a user with matching durable values."""

    session_factory = create_session_factory(database_engine)
    with session_scope(session_factory) as session:
        created = UserRepository(session).create(
            email="  Person@Example.COM ",
            display_name="  Example Person  ",
        )
        user_id = created.id

    with session_scope(session_factory) as session:
        retrieved = UserRepository(session).get(user_id)
        assert retrieved.email == "person@example.com"
        assert retrieved.display_name == "Example Person"
        assert retrieved.created_at is not None


def test_workspace_creation_persists_owner_membership(database_engine: Engine) -> None:
    """TC-3.4: workspace ownership and owner membership agree."""

    session_factory = create_session_factory(database_engine)
    with session_scope(session_factory) as session:
        user = UserRepository(session).create(email="owner@example.com", display_name="Owner")
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id,
            name="Research",
        )
        workspace_id = workspace.id
        user_id = user.id

    with session_scope(session_factory) as session:
        repository = WorkspaceRepository(session)
        retrieved = repository.get_for_user(workspace_id=workspace_id, user_id=user_id)
        membership = repository.get_membership(workspace_id=workspace_id, user_id=user_id)
        assert retrieved.owner_user_id == user_id
        assert membership.role is WorkspaceRole.OWNER


def test_workspace_role_hierarchy_rejects_insufficient_authority(
    database_engine: Engine,
) -> None:
    """Phase 14 roles preserve read access while bounding content mutations."""

    session_factory = create_session_factory(database_engine)
    with session_scope(session_factory) as session:
        users = UserRepository(session)
        owner = users.create(email="role-owner@example.com", display_name="Owner")
        admin = users.create(email="role-admin@example.com", display_name="Admin")
        member = users.create(email="role-member@example.com", display_name="Member")
        viewer = users.create(email="role-viewer@example.com", display_name="Viewer")
        workspaces = WorkspaceRepository(session)
        workspace = workspaces.create_with_owner(owner_user_id=owner.id, name="Roles")
        workspaces.add_member(
            workspace_id=workspace.id,
            user_id=admin.id,
            role=WorkspaceRole.ADMIN,
        )
        workspaces.add_member(workspace_id=workspace.id, user_id=member.id)
        workspaces.add_member(
            workspace_id=workspace.id,
            user_id=viewer.id,
            role=WorkspaceRole.VIEWER,
        )
        workspace_id = workspace.id
        owner_id, admin_id, member_id, viewer_id = owner.id, admin.id, member.id, viewer.id

    with session_scope(session_factory) as session:
        repository = WorkspaceRepository(session)
        assert (
            repository.require_role(
                workspace_id=workspace_id,
                user_id=owner_id,
                minimum_role=WorkspaceRole.OWNER,
            ).role
            is WorkspaceRole.OWNER
        )
        assert (
            repository.require_role(
                workspace_id=workspace_id,
                user_id=admin_id,
                minimum_role=WorkspaceRole.ADMIN,
            ).role
            is WorkspaceRole.ADMIN
        )
        assert (
            repository.require_role(
                workspace_id=workspace_id,
                user_id=member_id,
                minimum_role=WorkspaceRole.MEMBER,
            ).role
            is WorkspaceRole.MEMBER
        )
        assert (
            repository.require_role(
                workspace_id=workspace_id,
                user_id=viewer_id,
                minimum_role=WorkspaceRole.VIEWER,
            ).role
            is WorkspaceRole.VIEWER
        )
        with pytest.raises(WorkspaceAccessError):
            repository.require_role(
                workspace_id=workspace_id,
                user_id=viewer_id,
                minimum_role=WorkspaceRole.MEMBER,
            )


def test_forced_exception_rolls_back_multi_record_operation(database_engine: Engine) -> None:
    """TC-3.6: a failed user/workspace unit leaves no partial records."""

    session_factory = create_session_factory(database_engine)
    with (
        pytest.raises(RuntimeError, match="forced failure"),
        session_scope(session_factory) as session,
    ):
        user = UserRepository(session).create(email="rollback@example.com", display_name="Rollback")
        WorkspaceRepository(session).create_with_owner(owner_user_id=user.id, name="Discarded")
        raise RuntimeError("forced failure")

    with session_scope(session_factory) as session:
        assert session.scalar(select(func.count()).select_from(User)) == 0
        assert session.scalar(select(func.count()).select_from(Workspace)) == 0
        assert session.scalar(select(func.count()).select_from(WorkspaceMember)) == 0
