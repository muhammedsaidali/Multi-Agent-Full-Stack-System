"""Phase 07 multimodal persistence contract tests."""

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

from packages.domain import Base, VisualAssetType, VisualProcessingStatus


def _constraint_columns(
    table_name: str,
    constraint_type: type[object],
) -> set[frozenset[str]]:
    table = Base.metadata.tables[table_name]
    return {
        frozenset(column.name for column in constraint.columns)
        for constraint in table.constraints
        if isinstance(constraint, constraint_type)
    }


def test_multimodal_enum_values_are_stable() -> None:
    assert [item.value for item in VisualAssetType] == [
        "photograph",
        "screenshot",
        "chart",
        "table",
        "diagram",
        "pdf_image",
    ]
    assert [item.value for item in VisualProcessingStatus] == [
        "pending",
        "ready",
        "low_confidence",
        "unreadable",
        "failed",
    ]


def test_visual_assets_store_required_evidence_and_processing_metadata() -> None:
    table = Base.metadata.tables["visual_assets"]

    assert {
        "workspace_id",
        "document_version_id",
        "document_page_id",
        "original_asset_id",
        "thumbnail_asset_id",
        "visual_type",
        "status",
        "sha256",
        "media_type",
        "width_pixels",
        "height_pixels",
        "ocr_text",
        "vision_description",
        "structured_output",
        "confidence",
        "image_embedding",
        "text_embedding",
        "processor_version",
        "vision_model_version",
        "ocr_model_version",
        "image_embedding_model_version",
        "text_embedding_model_version",
        "failure_reason",
    } <= set(table.c.keys())


def test_visual_assets_enforce_exact_page_and_binary_ownership() -> None:
    foreign_keys = _constraint_columns("visual_assets", ForeignKeyConstraint)

    assert frozenset({"workspace_id", "document_version_id", "document_page_id"}) in foreign_keys
    assert frozenset({"workspace_id", "document_version_id", "original_asset_id"}) in foreign_keys
    assert frozenset({"workspace_id", "document_version_id", "thumbnail_asset_id"}) in foreign_keys

    asset_uniques = _constraint_columns("assets", UniqueConstraint)
    assert frozenset({"workspace_id", "document_version_id", "id"}) in asset_uniques


def test_visual_assets_enforce_dimensions_hash_and_confidence() -> None:
    checks = {
        str(constraint.sqltext)
        for constraint in Base.metadata.tables["visual_assets"].constraints
        if isinstance(constraint, CheckConstraint)
    }

    assert "char_length(sha256) = 64" in checks
    assert "width_pixels IS NULL OR width_pixels > 0" in checks
    assert "height_pixels IS NULL OR height_pixels > 0" in checks
    assert any("confidence >= 0" in check and "confidence <= 1" in check for check in checks)
