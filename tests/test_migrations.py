"""Offline verification for the frozen, reversible Alembic schema revision."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from packages.domain import Base

ROOT = Path(__file__).resolve().parents[1]
REVISION = "0001_initial_persistence"
REVISION_FILE = ROOT / "infrastructure" / "alembic" / "versions" / f"{REVISION}.py"


def run_alembic(*arguments: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def test_initial_upgrade_renders_every_domain_table_and_enum() -> None:
    """TC-3.1 dry run: the initial migration emits the entire PostgreSQL schema."""

    sql = run_alembic("upgrade", "head", "--sql")

    for table_name in Base.metadata.tables:
        assert f"CREATE TABLE {table_name}" in sql
    for enum_name in (
        "workspace_role",
        "document_status",
        "asset_kind",
        "ingestion_job_status",
        "message_role",
        "agent_run_status",
        "agent_step_status",
        "upload_status",
    ):
        assert f"CREATE TYPE {enum_name}" in sql


def test_initial_downgrade_renders_complete_cleanup() -> None:
    """TC-3.2 dry run: rollback drops every table and custom PostgreSQL type."""

    sql = run_alembic("downgrade", f"{REVISION}:base", "--sql")

    for table_name in Base.metadata.tables:
        assert f"DROP TABLE {table_name}" in sql
    assert sql.count("DROP TYPE ") == 7


def test_current_head_downgrade_includes_upload_lifecycle_cleanup() -> None:
    """Phase 04 rollback removes its constraint, columns, and upload enum."""

    sql = run_alembic("downgrade", "head:base", "--sql")

    assert "DROP CONSTRAINT uq_document_versions_workspace_id_sha256" in sql
    assert "DROP COLUMN upload_status" in sql
    assert "DROP TYPE upload_status" in sql
    assert sql.count("DROP TYPE ") == 8


def test_initial_revision_is_frozen_from_future_model_changes() -> None:
    """Historical migrations must not import mutable application metadata."""

    source = REVISION_FILE.read_text(encoding="utf-8")
    assert "packages.domain" not in source
    assert "Base.metadata" not in source
