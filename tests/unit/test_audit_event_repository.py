"""Phase 14 durable, tenant-scoped, secret-safe audit ledger tests."""

from collections.abc import Iterator
from sqlite3 import Connection as SQLiteConnection

import pytest
from sqlalchemy import Engine, create_engine, event

from packages.domain import Base
from packages.storage import create_session_factory, session_scope
from packages.storage.repositories import (
    AuditEventRepository,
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


def test_records_workspace_action_without_secret_values(database_engine: Engine) -> None:
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        owner = UserRepository(session).create(email="owner@example.com", display_name="Owner")
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=owner.id,
            name="Audited",
        )
        recorded = AuditEventRepository(session).record(
            workspace_id=workspace.id,
            actor_user_id=owner.id,
            action="document.delete",
            resource_type="document",
            resource_id=workspace.id,
            outcome="success",
            request_id="request-123",
            details={
                "role": "owner",
                "authorization_token": "Bearer never-store-this",
                "reason": "user requested deletion password=never-store-this-either",
            },
        )
        workspace_id = workspace.id

        assert recorded.details["role"] == "owner"
        assert recorded.details["authorization_token"] == "[REDACTED]"
        assert "never-store" not in str(recorded.details)

    with session_scope(factory) as session:
        events = AuditEventRepository(session).list_for_workspace(workspace_id)
        assert len(events) == 1
        assert events[0].action == "document.delete"
        assert events[0].request_id == "request-123"


def test_workspace_queries_cannot_cross_tenant_boundary(database_engine: Engine) -> None:
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        owner = UserRepository(session).create(email="owner@example.com", display_name="Owner")
        first = WorkspaceRepository(session).create_with_owner(
            owner_user_id=owner.id,
            name="First",
        )
        second = WorkspaceRepository(session).create_with_owner(
            owner_user_id=owner.id,
            name="Second",
        )
        repository = AuditEventRepository(session)
        repository.record(
            workspace_id=first.id,
            actor_user_id=owner.id,
            action="document.upload",
            resource_type="document",
            outcome="success",
        )

        assert len(repository.list_for_workspace(first.id)) == 1
        assert repository.list_for_workspace(second.id) == ()


@pytest.mark.parametrize("outcome", ["", "ok", "SUCCESS", "unknown"])
def test_rejects_unsupported_outcomes(database_engine: Engine, outcome: str) -> None:
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session, pytest.raises(ValueError, match="outcome"):
        AuditEventRepository(session).record(
            action="auth.login",
            resource_type="session",
            outcome=outcome,
        )
