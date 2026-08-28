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
        "ingestion_stage",
        "page_extraction_method",
        "visual_asset_type",
        "visual_processing_status",
        "retrieval_event_decision",
    ):
        assert f"CREATE TYPE {enum_name}" in sql


def test_initial_downgrade_renders_complete_cleanup() -> None:
    """TC-3.2 dry run: rollback drops every table and custom PostgreSQL type."""

    sql = run_alembic("downgrade", "head:base", "--sql")

    for table_name in Base.metadata.tables:
        assert f"DROP TABLE {table_name}" in sql
    for enum_name in (
        "workspace_role",
        "document_status",
        "asset_kind",
        "ingestion_job_status",
        "message_role",
        "agent_run_status",
        "agent_step_status",
        "upload_status",
        "ingestion_stage",
        "page_extraction_method",
        "visual_asset_type",
        "visual_processing_status",
        "retrieval_event_decision",
    ):
        assert f"DROP TYPE {enum_name}" in sql


def test_phase04_downgrade_includes_upload_lifecycle_cleanup() -> None:
    """Phase 04 rollback removes its constraint, columns, and upload enum."""

    sql = run_alembic(
        "downgrade",
        "0002_upload_lifecycle:0001_initial_persistence",
        "--sql",
    )

    assert "DROP CONSTRAINT uq_document_versions_workspace_id_sha256" in sql
    assert "DROP COLUMN upload_status" in sql
    assert "DROP TYPE upload_status" in sql


def test_phase05_downgrade_restores_original_ingestion_schema() -> None:
    """Phase 05 rollback removes stages, metadata, and its expanded status type."""

    sql = run_alembic(
        "downgrade",
        "0003_ingestion_lifecycle:0002_upload_lifecycle",
        "--sql",
    )

    assert "DROP INDEX ix_ingestion_jobs_workspace_id_stage" in sql
    assert "DROP COLUMN document_version_id" in sql
    assert "DROP TYPE ingestion_stage" in sql
    assert "ALTER TYPE ingestion_job_status_legacy RENAME TO ingestion_job_status" in sql


def test_phase06_downgrade_removes_traceable_chunk_schema() -> None:
    """Phase 06 rollback removes parent-child chunks and added page metadata."""

    sql = run_alembic(
        "downgrade",
        "0004_document_processing:0003_ingestion_lifecycle",
        "--sql",
    )

    assert "DROP TABLE document_child_chunks" in sql
    assert "DROP TABLE document_parent_chunks" in sql
    assert "DROP COLUMN extraction_method" in sql
    assert "DROP TYPE page_extraction_method" in sql


def test_phase07_downgrade_removes_multimodal_schema() -> None:
    """Phase 07 rollback removes visual metadata and restores the prior asset key."""

    sql = run_alembic(
        "downgrade",
        "0005_multimodal_processing:0004_document_processing",
        "--sql",
    )

    assert "DROP TABLE visual_assets" in sql
    assert "DROP TYPE visual_processing_status" in sql
    assert "DROP TYPE visual_asset_type" in sql
    assert "DROP CONSTRAINT uq_assets_workspace_version_id" in sql


def test_phase08_downgrade_removes_retrieval_diagnostics() -> None:
    """Phase 08 rollback removes candidate traces and their decision enum."""

    sql = run_alembic(
        "downgrade",
        "0006_retrieval_diagnostics:0005_multimodal_processing",
        "--sql",
    )

    assert "DROP TABLE retrieval_hits" in sql
    assert "DROP TABLE retrieval_events" in sql
    assert "DROP TYPE retrieval_event_decision" in sql


def test_phase09_downgrade_restores_page_only_citations() -> None:
    """Phase 09 rollback refuses data loss and restores page nullability safely."""

    sql = run_alembic(
        "downgrade",
        "0007_grounded_citations:0006_retrieval_diagnostics",
        "--sql",
    )

    assert "cannot downgrade while asset-only citations exist" in sql
    assert "DROP CONSTRAINT ck_citations_source_present" in sql
    assert "ALTER COLUMN document_page_id SET NOT NULL" in sql


def test_phase10_downgrade_removes_memory_records_and_supporting_key() -> None:
    """Phase 10 rollback removes summaries, rewrites, and influence records."""

    sql = run_alembic(
        "downgrade",
        "0008_conversation_memory:0007_grounded_citations",
        "--sql",
    )

    assert "DROP TABLE query_rewrite_influences" in sql
    assert "DROP TABLE query_rewrites" in sql
    assert "DROP TABLE conversation_summaries" in sql
    assert "DROP CONSTRAINT workspace_conversation_id" in sql


def test_phase12_authentication_migration_is_reversible() -> None:
    """Phase 12 rollback removes bearer sessions and legacy-compatible credentials."""

    upgrade_sql = run_alembic("upgrade", "0008_conversation_memory:0009_authentication", "--sql")
    assert "ADD COLUMN password_hash" in upgrade_sql
    assert "CREATE TABLE auth_sessions" in upgrade_sql
    assert "UNIQUE (token_hash)" in upgrade_sql

    downgrade_sql = run_alembic(
        "downgrade", "0009_authentication:0008_conversation_memory", "--sql"
    )
    assert "DROP TABLE auth_sessions" in downgrade_sql
    assert "DROP COLUMN password_hash" in downgrade_sql


def test_phase12_run_retrieval_link_is_reversible() -> None:
    """Phase 12 links measured retrieval attempts to an inspectable run."""

    upgrade_sql = run_alembic("upgrade", "0009_authentication:0010_agent_run_retrieval", "--sql")
    assert "ADD COLUMN agent_run_id" in upgrade_sql
    assert "FOREIGN KEY(workspace_id, agent_run_id)" in upgrade_sql
    assert "ix_retrieval_events_workspace_id_agent_run_created_at" in upgrade_sql

    downgrade_sql = run_alembic(
        "downgrade", "0010_agent_run_retrieval:0009_authentication", "--sql"
    )
    assert "DROP COLUMN agent_run_id" in downgrade_sql


def test_phase14_workspace_roles_are_reversible() -> None:
    """Phase 14 expands roles and safely maps them during rollback."""

    upgrade_sql = run_alembic("upgrade", "0010_agent_run_retrieval:0011_workspace_roles", "--sql")
    assert (
        "CREATE TYPE workspace_role_v2 AS ENUM ('OWNER', 'ADMIN', 'MEMBER', 'VIEWER')"
        in upgrade_sql
    )
    assert "ALTER COLUMN role TYPE workspace_role_v2" in upgrade_sql
    assert "ALTER TYPE workspace_role_v2 RENAME TO workspace_role" in upgrade_sql

    downgrade_sql = run_alembic(
        "downgrade", "0011_workspace_roles:0010_agent_run_retrieval", "--sql"
    )
    assert "WHERE role IN ('ADMIN', 'VIEWER')" in downgrade_sql
    assert "CREATE TYPE workspace_role_v1 AS ENUM ('OWNER', 'MEMBER')" in downgrade_sql
    assert "ALTER TYPE workspace_role_v1 RENAME TO workspace_role" in downgrade_sql


def test_phase14_refresh_credentials_are_reversible() -> None:
    """Phase 14 adds digest-only refresh rotation state without touching raw tokens."""

    upgrade_sql = run_alembic("upgrade", "0011_workspace_roles:0012_session_refresh", "--sql")
    assert "ADD COLUMN refresh_token_hash VARCHAR(64)" in upgrade_sql
    assert "ADD COLUMN refresh_expires_at" in upgrade_sql
    assert "UNIQUE (refresh_token_hash)" in upgrade_sql

    downgrade_sql = run_alembic("downgrade", "0012_session_refresh:0011_workspace_roles", "--sql")
    assert "DROP COLUMN refresh_expires_at" in downgrade_sql
    assert "DROP COLUMN refresh_token_hash" in downgrade_sql


def test_phase14_audit_events_are_reversible() -> None:
    """Phase 14 adds and cleanly removes the privileged-action audit ledger."""

    upgrade_sql = run_alembic("upgrade", "0012_session_refresh:0013_audit_events", "--sql")
    assert "CREATE TABLE audit_events" in upgrade_sql
    assert "ck_audit_events_outcome_allowed" in upgrade_sql
    assert "ix_audit_events_workspace_created_at" in upgrade_sql

    downgrade_sql = run_alembic("downgrade", "0013_audit_events:0012_session_refresh", "--sql")
    assert "DROP TABLE audit_events" in downgrade_sql


def test_initial_revision_is_frozen_from_future_model_changes() -> None:
    """Historical migrations must not import mutable application metadata."""

    source = REVISION_FILE.read_text(encoding="utf-8")
    assert "packages.domain" not in source
    assert "Base.metadata" not in source
