"""Tests for lazy database construction, transactions, and readiness."""

from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock, patch

import pytest
from sqlalchemy import create_engine, text

from packages.config import PersistenceSettings
from packages.storage import (
    check_database_health,
    create_database_engine,
    create_session_factory,
    session_scope,
)

pytestmark = pytest.mark.unit


def test_engine_factory_is_lazy_and_uses_configured_pool() -> None:
    """Constructing an engine configures its pool without making a connection."""

    settings = cast(
        PersistenceSettings,
        SimpleNamespace(
            database_url="postgresql+psycopg://app@database:5432/app",
            database_echo=True,
            database_pool_size=7,
            database_pool_timeout_seconds=12.5,
        ),
    )
    sentinel = Mock()

    with patch("packages.storage.database.create_engine", return_value=sentinel) as factory:
        engine = create_database_engine(settings)

    assert engine is sentinel
    factory.assert_called_once_with(
        "postgresql+psycopg://app@database:5432/app",
        echo=True,
        pool_pre_ping=True,
        pool_size=7,
        pool_timeout=12.5,
    )


def test_session_scope_commits_successful_unit_of_work() -> None:
    """A successful unit of work is durable after its session closes."""

    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE records (value TEXT NOT NULL)"))
    session_factory = create_session_factory(engine)

    with session_scope(session_factory) as session:
        session.execute(text("INSERT INTO records (value) VALUES ('kept')"))

    with engine.connect() as connection:
        assert connection.execute(text("SELECT value FROM records")).scalar_one() == "kept"
    engine.dispose()


def test_session_scope_rolls_back_failed_unit_of_work() -> None:
    """A forced exception leaves no partially committed records."""

    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE records (value TEXT NOT NULL)"))
    session_factory = create_session_factory(engine)

    with (
        pytest.raises(RuntimeError, match="forced failure"),
        session_scope(session_factory) as session,
    ):
        session.execute(text("INSERT INTO records (value) VALUES ('discarded')"))
        raise RuntimeError("forced failure")

    with engine.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM records")).scalar_one() == 0
    engine.dispose()


def test_database_health_reports_success_and_safe_failure() -> None:
    """Readiness probes work while avoiding driver or connection-string disclosure."""

    engine = create_engine("sqlite+pysqlite:///:memory:")
    assert check_database_health(engine).healthy is True

    engine.dispose()
    engine = create_engine("sqlite+pysqlite:///missing/parent/database.db")
    health = check_database_health(engine)

    assert health.healthy is False
    assert health.detail is not None
    assert "sqlite" not in health.detail.lower()
    assert "missing" not in health.detail.lower()
