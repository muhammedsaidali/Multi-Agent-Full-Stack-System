"""Phase 06 page and parent-child traceability schema tests."""

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

from packages.domain import Base, PageExtractionMethod


def constraint_columns(table_name: str, constraint_type: type[object]) -> set[frozenset[str]]:
    table = Base.metadata.tables[table_name]
    return {
        frozenset(column.name for column in constraint.columns)
        for constraint in table.constraints
        if isinstance(constraint, constraint_type)
    }


def test_page_extraction_methods_are_stable() -> None:
    assert [method.value for method in PageExtractionMethod] == ["text", "ocr", "empty"]


def test_parent_and_child_chunks_have_stable_workspace_identity() -> None:
    for table_name in ("document_parent_chunks", "document_child_chunks"):
        table = Base.metadata.tables[table_name]
        assert {"workspace_id", "document_version_id", "document_page_id"} <= set(table.c.keys())
        assert {"stable_id", "ordinal", "content", "start_offset", "end_offset"} <= set(
            table.c.keys()
        )
        assert {"parser_version", "chunker_version"} <= set(table.c.keys())
        assert frozenset({"workspace_id", "stable_id"}) in constraint_columns(
            table_name, UniqueConstraint
        )


def test_every_child_has_one_exact_parent_version_and_page_foreign_key() -> None:
    child_foreign_keys = constraint_columns("document_child_chunks", ForeignKeyConstraint)

    assert (
        frozenset({"workspace_id", "document_version_id", "document_page_id", "parent_chunk_id"})
        in child_foreign_keys
    )


def test_chunk_offsets_and_content_are_database_validated() -> None:
    for table_name in ("document_parent_chunks", "document_child_chunks"):
        checks = {
            str(constraint.sqltext)
            for constraint in Base.metadata.tables[table_name].constraints
            if isinstance(constraint, CheckConstraint)
        }
        assert "char_length(content) > 0" in checks
        assert any("start_offset >= 0" in check for check in checks)
