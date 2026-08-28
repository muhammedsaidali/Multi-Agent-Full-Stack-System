"""Structural tests for the complete Phase 03 relational domain schema."""

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint, Uuid
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from packages.domain import Base

EXPECTED_TABLES = {
    "agent_runs",
    "agent_steps",
    "assets",
    "audit_events",
    "auth_sessions",
    "citations",
    "conversations",
    "conversation_summaries",
    "document_child_chunks",
    "document_pages",
    "document_parent_chunks",
    "document_versions",
    "documents",
    "feedback",
    "ingestion_jobs",
    "messages",
    "query_rewrite_influences",
    "query_rewrites",
    "retrieval_events",
    "retrieval_hits",
    "users",
    "visual_assets",
    "workspace_members",
    "workspaces",
}

WORKSPACE_SCOPED_TABLES = EXPECTED_TABLES - {
    "audit_events",
    "auth_sessions",
    "users",
    "workspaces",
}


def test_schema_contains_every_planned_entity() -> None:
    """All planned entities through Phase 08 have durable tables."""

    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_every_entity_has_uuid_and_audit_timestamps() -> None:
    """Public IDs and audit timestamps are consistent across the schema."""

    for table in Base.metadata.sorted_tables:
        assert isinstance(table.c.id.type, Uuid), table.name
        assert table.c.id.primary_key, table.name
        assert table.c.created_at.nullable is False, table.name
        assert table.c.updated_at.nullable is False, table.name


def test_all_tenant_data_has_explicit_workspace_ownership() -> None:
    """No tenant data table can be queried without an explicit workspace key."""

    for table_name in WORKSPACE_SCOPED_TABLES:
        table = Base.metadata.tables[table_name]
        assert table.c.workspace_id.nullable is False, table_name


def test_soft_deletion_is_available_on_restorable_records() -> None:
    """Workspaces, documents, and conversations retain auditable deletion state."""

    for table_name in ("workspaces", "documents", "conversations"):
        assert "deleted_at" in Base.metadata.tables[table_name].c


def test_child_foreign_keys_include_workspace_boundary() -> None:
    """Child-parent links cannot silently point across workspaces."""

    expected = {
        "document_versions": {"workspace_id", "document_id"},
        "document_pages": {"workspace_id", "document_version_id"},
        "document_parent_chunks": {"workspace_id", "document_version_id", "document_page_id"},
        "visual_assets": {"workspace_id", "document_version_id"},
        "messages": {"workspace_id", "conversation_id"},
        "conversation_summaries": {"workspace_id", "conversation_id"},
        "query_rewrites": {"workspace_id", "conversation_id", "source_message_id"},
        "query_rewrite_influences": {
            "workspace_id",
            "conversation_id",
            "query_rewrite_id",
        },
        "agent_steps": {"workspace_id", "agent_run_id"},
    }
    for table_name, columns in expected.items():
        constraints = [
            constraint
            for constraint in Base.metadata.tables[table_name].constraints
            if isinstance(constraint, ForeignKeyConstraint)
        ]
        assert any(
            {column.name for column in constraint.columns} == columns for constraint in constraints
        )


def test_critical_uniqueness_and_validation_constraints_exist() -> None:
    """Ordering, membership, and feedback invariants are database-enforced."""

    membership = Base.metadata.tables["workspace_members"]
    membership_uniques = {
        frozenset(column.name for column in constraint.columns)
        for constraint in membership.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert frozenset({"workspace_id", "user_id"}) in membership_uniques

    feedback = Base.metadata.tables["feedback"]
    checks = {
        str(constraint.sqltext)
        for constraint in feedback.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert "rating IN (-1, 1)" in checks

    versions = Base.metadata.tables["document_versions"]
    version_uniques = {
        frozenset(column.name for column in constraint.columns)
        for constraint in versions.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert frozenset({"workspace_id", "sha256"}) in version_uniques
    assert {"original_filename", "media_type", "upload_status"} <= set(versions.c.keys())

    jobs = Base.metadata.tables["ingestion_jobs"]
    job_uniques = {
        frozenset(column.name for column in constraint.columns)
        for constraint in jobs.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert frozenset({"workspace_id", "document_version_id"}) in job_uniques
    assert {
        "stage",
        "progress_percent",
        "max_attempts",
        "failure_code",
        "cancel_requested_at",
        "heartbeat_at",
    } <= set(jobs.c.keys())

    pages = Base.metadata.tables["document_pages"]
    assert {
        "normalized_text",
        "width_points",
        "height_points",
        "extraction_method",
        "text_length",
        "text_sha256",
        "parser_version",
    } <= set(pages.c.keys())

    citations = Base.metadata.tables["citations"]
    citation_checks = {
        str(constraint.sqltext)
        for constraint in citations.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert "document_page_id IS NOT NULL OR asset_id IS NOT NULL" in citation_checks
    assert citations.c.document_page_id.nullable

    children = Base.metadata.tables["document_child_chunks"]
    child_foreign_keys = [
        constraint
        for constraint in children.constraints
        if isinstance(constraint, ForeignKeyConstraint)
    ]
    assert any(
        {column.name for column in constraint.columns}
        == {"workspace_id", "document_version_id", "document_page_id", "parent_chunk_id"}
        for constraint in child_foreign_keys
    )


def test_every_table_compiles_for_postgresql() -> None:
    """The typed metadata emits valid, named PostgreSQL table DDL."""

    dialect = postgresql.dialect()
    for table in Base.metadata.sorted_tables:
        ddl = str(CreateTable(table).compile(dialect=dialect))
        assert f"CREATE TABLE {table.name}" in ddl
        assert "UUID NOT NULL" in ddl
        assert f"CONSTRAINT pk_{table.name} PRIMARY KEY" in ddl
