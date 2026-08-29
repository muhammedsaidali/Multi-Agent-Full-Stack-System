"""Typed relational entities for durable, workspace-owned application state."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from packages.domain.enums import (
    AgentRunStatus,
    AgentStepStatus,
    AssetKind,
    DocumentStatus,
    IngestionJobStatus,
    IngestionStage,
    MessageRole,
    PageExtractionMethod,
    RetrievalEventDecision,
    UploadStatus,
    VisualAssetType,
    VisualProcessingStatus,
    WorkspaceRole,
)

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative root shared by models and Alembic."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UUIDPrimaryKeyMixin:
    """Use non-sequential public identifiers for every domain entity."""

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)


class TimestampMixin:
    """Track creation and last update using database-side UTC timestamps."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class SoftDeleteMixin:
    """Retain auditable records while excluding them from normal queries."""

    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One globally unique application identity."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("char_length(trim(email)) > 0", name="email_not_blank"),
        CheckConstraint("char_length(trim(display_name)) > 0", name="display_name_not_blank"),
    )

    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(512))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AuthSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One revocable bearer session whose raw token is never persisted."""

    __tablename__ = "auth_sessions"
    __table_args__ = (
        CheckConstraint("char_length(token_hash) = 64", name="token_hash_sha256"),
        CheckConstraint(
            "refresh_token_hash IS NULL OR char_length(refresh_token_hash) = 64",
            name="refresh_token_hash_sha256",
        ),
        Index("ix_auth_sessions_user_id_expires_at", "user_id", "expires_at"),
        Index("ix_auth_sessions_expires_at_revoked_at", "expires_at", "revoked_at"),
        Index(
            "ix_auth_sessions_refresh_expires_at_revoked_at",
            "refresh_expires_at",
            "revoked_at",
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    refresh_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    refresh_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Workspace(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """The tenant boundary for all user-owned application data."""

    __tablename__ = "workspaces"
    __table_args__ = (
        CheckConstraint("char_length(trim(name)) > 0", name="name_not_blank"),
        Index("ix_workspaces_owner_user_id_deleted_at", "owner_user_id", "deleted_at"),
    )

    owner_user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)


class WorkspaceMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A user's membership and role inside one workspace."""

    __tablename__ = "workspace_members"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[WorkspaceRole] = mapped_column(
        Enum(WorkspaceRole, name="workspace_role"),
        nullable=False,
    )


class AuditEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One append-only security-relevant action without request secrets or payloads."""

    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint("char_length(trim(action)) > 0", name="action_not_blank"),
        CheckConstraint("char_length(trim(resource_type)) > 0", name="resource_type_not_blank"),
        CheckConstraint("outcome IN ('success', 'denied', 'failure')", name="outcome_allowed"),
        Index("ix_audit_events_workspace_created_at", "workspace_id", "created_at"),
        Index("ix_audit_events_actor_created_at", "actor_user_id", "created_at"),
        Index("ix_audit_events_action_created_at", "action", "created_at"),
    )

    workspace_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
    )
    actor_user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(100))
    details: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)


class Document(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """A logical document owned by exactly one workspace."""

    __tablename__ = "documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "created_by_user_id"],
            ["workspace_members.workspace_id", "workspace_members.user_id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("workspace_id", "id"),
        CheckConstraint("char_length(trim(title)) > 0", name="title_not_blank"),
        CheckConstraint("current_version_number >= 0", name="version_nonnegative"),
        Index("ix_documents_workspace_id_deleted_at", "workspace_id", "deleted_at"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_by_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    source_filename: Mapped[str | None] = mapped_column(String(500))
    media_type: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[DocumentStatus] = mapped_column(
        Enum(DocumentStatus, name="document_status"),
        nullable=False,
        default=DocumentStatus.PENDING,
    )
    current_version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class DocumentVersion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An immutable source revision of a logical document."""

    __tablename__ = "document_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("workspace_id", "sha256"),
        UniqueConstraint("document_id", "version_number"),
        CheckConstraint("version_number > 0", name="version_positive"),
        CheckConstraint("size_bytes >= 0", name="size_nonnegative"),
        Index("ix_document_versions_workspace_id_document_id", "workspace_id", "document_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    object_key: Mapped[str | None] = mapped_column(String(1024))
    original_filename: Mapped[str | None] = mapped_column(String(500))
    media_type: Mapped[str | None] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    upload_status: Mapped[UploadStatus] = mapped_column(
        Enum(UploadStatus, name="upload_status"),
        nullable=False,
        default=UploadStatus.PENDING,
    )


class DocumentPage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One page-level evidence boundary within a document version."""

    __tablename__ = "document_pages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id"],
            ["document_versions.workspace_id", "document_versions.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("workspace_id", "document_version_id", "id"),
        UniqueConstraint("document_version_id", "page_number"),
        CheckConstraint("page_number > 0", name="page_number_positive"),
        CheckConstraint("width_points IS NULL OR width_points > 0", name="width_positive"),
        CheckConstraint("height_points IS NULL OR height_points > 0", name="height_positive"),
        CheckConstraint("text_length >= 0", name="text_length_nonnegative"),
        CheckConstraint("char_length(text_sha256) = 64", name="text_sha256_length"),
        Index(
            "ix_document_pages_workspace_id_document_version_id",
            "workspace_id",
            "document_version_id",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_text: Mapped[str | None] = mapped_column(Text)
    normalized_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    width_points: Mapped[float | None] = mapped_column(Float)
    height_points: Mapped[float | None] = mapped_column(Float)
    extraction_method: Mapped[PageExtractionMethod] = mapped_column(
        Enum(PageExtractionMethod, name="page_extraction_method"),
        nullable=False,
        default=PageExtractionMethod.EMPTY,
    )
    text_length: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    text_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    parser_version: Mapped[str] = mapped_column(String(100), nullable=False)
    page_metadata: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)


class DocumentParentChunk(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One structurally coherent parent passage owned by a source page."""

    __tablename__ = "document_parent_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "document_page_id"],
            [
                "document_pages.workspace_id",
                "document_pages.document_version_id",
                "document_pages.id",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("workspace_id", "document_version_id", "document_page_id", "id"),
        UniqueConstraint("workspace_id", "stable_id"),
        UniqueConstraint("document_page_id", "ordinal"),
        CheckConstraint("ordinal >= 0", name="ordinal_nonnegative"),
        CheckConstraint("char_length(content) > 0", name="content_not_empty"),
        CheckConstraint("char_length(stable_id) = 64", name="stable_id_length"),
        CheckConstraint(
            "(start_offset IS NULL AND end_offset IS NULL) OR "
            "(start_offset >= 0 AND end_offset > start_offset)",
            name="offsets_valid",
        ),
        Index(
            "ix_document_parent_chunks_workspace_id_document_version_id",
            "workspace_id",
            "document_version_id",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_page_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    stable_id: Mapped[str] = mapped_column(String(64), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    start_offset: Mapped[int | None] = mapped_column(Integer)
    end_offset: Mapped[int | None] = mapped_column(Integer)
    parser_version: Mapped[str] = mapped_column(String(100), nullable=False)
    chunker_version: Mapped[str] = mapped_column(String(100), nullable=False)


class DocumentChildChunk(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One retrievable child passage with an enforced exact parent and page."""

    __tablename__ = "document_child_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "document_page_id"],
            [
                "document_pages.workspace_id",
                "document_pages.document_version_id",
                "document_pages.id",
            ],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "document_page_id", "parent_chunk_id"],
            [
                "document_parent_chunks.workspace_id",
                "document_parent_chunks.document_version_id",
                "document_parent_chunks.document_page_id",
                "document_parent_chunks.id",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("workspace_id", "stable_id"),
        UniqueConstraint("parent_chunk_id", "ordinal"),
        CheckConstraint("ordinal >= 0", name="ordinal_nonnegative"),
        CheckConstraint("char_length(content) > 0", name="content_not_empty"),
        CheckConstraint("char_length(stable_id) = 64", name="stable_id_length"),
        CheckConstraint(
            "(start_offset IS NULL AND end_offset IS NULL) OR "
            "(start_offset >= 0 AND end_offset > start_offset)",
            name="offsets_valid",
        ),
        Index(
            "ix_document_child_chunks_workspace_id_document_version_id",
            "workspace_id",
            "document_version_id",
        ),
        Index(
            "ix_document_child_chunks_workspace_id_parent_chunk_id",
            "workspace_id",
            "parent_chunk_id",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_page_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    parent_chunk_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    stable_id: Mapped[str] = mapped_column(String(64), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    start_offset: Mapped[int | None] = mapped_column(Integer)
    end_offset: Mapped[int | None] = mapped_column(Integer)
    parser_version: Mapped[str] = mapped_column(String(100), nullable=False)
    chunker_version: Mapped[str] = mapped_column(String(100), nullable=False)


class Asset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A retained source, page image, figure, table, or derived binary."""

    __tablename__ = "assets"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id"],
            ["document_versions.workspace_id", "document_versions.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "document_page_id"],
            [
                "document_pages.workspace_id",
                "document_pages.document_version_id",
                "document_pages.id",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint(
            "workspace_id",
            "document_version_id",
            "id",
            name="uq_assets_workspace_version_id",
        ),
        CheckConstraint("char_length(trim(object_key)) > 0", name="object_key_not_blank"),
        CheckConstraint("size_bytes >= 0", name="size_nonnegative"),
        CheckConstraint("char_length(sha256) = 64", name="sha256_length"),
        Index("ix_assets_workspace_id_document_version_id", "workspace_id", "document_version_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_page_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    kind: Mapped[AssetKind] = mapped_column(Enum(AssetKind, name="asset_kind"), nullable=False)
    object_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    media_type: Mapped[str] = mapped_column(String(255), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)


class VisualAsset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One traceable occurrence of an enriched visual evidence item."""

    __tablename__ = "visual_assets"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id"],
            ["document_versions.workspace_id", "document_versions.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "document_page_id"],
            [
                "document_pages.workspace_id",
                "document_pages.document_version_id",
                "document_pages.id",
            ],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "original_asset_id"],
            ["assets.workspace_id", "assets.document_version_id", "assets.id"],
            name="fk_visual_assets_original_asset",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id", "thumbnail_asset_id"],
            ["assets.workspace_id", "assets.document_version_id", "assets.id"],
            name="fk_visual_assets_thumbnail_asset",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("workspace_id", "id"),
        CheckConstraint("char_length(sha256) = 64", name="sha256_length"),
        CheckConstraint("width_pixels IS NULL OR width_pixels > 0", name="width_positive"),
        CheckConstraint("height_pixels IS NULL OR height_pixels > 0", name="height_positive"),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence_range",
        ),
        CheckConstraint(
            "thumbnail_asset_id IS NULL OR thumbnail_asset_id <> original_asset_id",
            name="thumbnail_distinct",
        ),
        CheckConstraint(
            "failure_reason IS NULL OR char_length(trim(failure_reason)) > 0",
            name="failure_reason_not_blank",
        ),
        Index("ix_visual_assets_workspace_id_sha256", "workspace_id", "sha256"),
        Index(
            "ix_visual_assets_workspace_id_document_version_id",
            "workspace_id",
            "document_version_id",
        ),
        Index("ix_visual_assets_workspace_id_status", "workspace_id", "status"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_page_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    original_asset_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    thumbnail_asset_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    visual_type: Mapped[VisualAssetType] = mapped_column(
        Enum(VisualAssetType, name="visual_asset_type"),
        nullable=False,
    )
    status: Mapped[VisualProcessingStatus] = mapped_column(
        Enum(VisualProcessingStatus, name="visual_processing_status"),
        nullable=False,
        default=VisualProcessingStatus.PENDING,
    )
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    media_type: Mapped[str] = mapped_column(String(255), nullable=False)
    width_pixels: Mapped[int | None] = mapped_column(Integer)
    height_pixels: Mapped[int | None] = mapped_column(Integer)
    ocr_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    vision_description: Mapped[str | None] = mapped_column(Text)
    structured_output: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    confidence: Mapped[float | None] = mapped_column(Float)
    image_embedding: Mapped[list[float] | None] = mapped_column(JSON)
    text_embedding: Mapped[list[float] | None] = mapped_column(JSON)
    processor_version: Mapped[str] = mapped_column(String(100), nullable=False)
    vision_model_version: Mapped[str | None] = mapped_column(String(255))
    ocr_model_version: Mapped[str | None] = mapped_column(String(255))
    image_embedding_model_version: Mapped[str | None] = mapped_column(String(255))
    text_embedding_model_version: Mapped[str | None] = mapped_column(String(255))
    failure_reason: Mapped[str | None] = mapped_column(Text)


class IngestionJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A durable request to process one document."""

    __tablename__ = "ingestion_jobs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id"],
            ["document_versions.workspace_id", "document_versions.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "requested_by_user_id"],
            ["workspace_members.workspace_id", "workspace_members.user_id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint("attempt_count >= 0", name="attempt_count_nonnegative"),
        CheckConstraint("max_attempts > 0", name="max_attempts_positive"),
        CheckConstraint(
            "progress_percent >= 0 AND progress_percent <= 100",
            name="progress_percent_range",
        ),
        UniqueConstraint("workspace_id", "document_version_id"),
        Index("ix_ingestion_jobs_workspace_id_status", "workspace_id", "status"),
        Index("ix_ingestion_jobs_workspace_id_stage", "workspace_id", "stage"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    requested_by_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[IngestionJobStatus] = mapped_column(
        Enum(IngestionJobStatus, name="ingestion_job_status"),
        nullable=False,
        default=IngestionJobStatus.QUEUED,
    )
    stage: Mapped[IngestionStage] = mapped_column(
        Enum(IngestionStage, name="ingestion_stage"),
        nullable=False,
        default=IngestionStage.QUEUED,
    )
    progress_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=4)
    failure_code: Mapped[str | None] = mapped_column(String(100))
    last_error: Mapped[str | None] = mapped_column(Text)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Conversation(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """A durable, workspace-scoped dialogue."""

    __tablename__ = "conversations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "created_by_user_id"],
            ["workspace_members.workspace_id", "workspace_members.user_id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("workspace_id", "id"),
        CheckConstraint("char_length(trim(title)) > 0", name="title_not_blank"),
        Index("ix_conversations_workspace_id_deleted_at", "workspace_id", "deleted_at"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_by_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)


class Message(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One ordered message in a conversation."""

    __tablename__ = "messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint(
            "workspace_id",
            "conversation_id",
            "id",
            name="workspace_conversation_id",
        ),
        UniqueConstraint("conversation_id", "sequence_number"),
        CheckConstraint("sequence_number > 0", name="sequence_positive"),
        CheckConstraint("char_length(trim(content)) > 0", name="content_not_blank"),
        Index("ix_messages_workspace_id_conversation_id", "workspace_id", "conversation_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    role: Mapped[MessageRole] = mapped_column(
        Enum(MessageRole, name="message_role"), nullable=False
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(255))


class ConversationSummary(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A bounded durable summary of an ordered conversation prefix."""

    __tablename__ = "conversation_summaries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "conversation_id", "id"),
        UniqueConstraint("conversation_id", "last_sequence_number"),
        CheckConstraint("first_sequence_number > 0", name="first_sequence_positive"),
        CheckConstraint(
            "last_sequence_number >= first_sequence_number",
            name="sequence_range_valid",
        ),
        CheckConstraint("token_count > 0", name="token_count_positive"),
        CheckConstraint("char_length(trim(content)) > 0", name="content_not_blank"),
        Index(
            "ix_conversation_summaries_workspace_conversation_last_sequence",
            "workspace_id",
            "conversation_id",
            "last_sequence_number",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    first_sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    last_sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    source_message_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    model_name: Mapped[str] = mapped_column(String(255), nullable=False)


class QueryRewrite(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A standalone query derived from one persisted user message."""

    __tablename__ = "query_rewrites"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id", "source_message_id"],
            ["messages.workspace_id", "messages.conversation_id", "messages.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "conversation_id", "id"),
        UniqueConstraint("conversation_id", "source_message_id"),
        CheckConstraint("char_length(trim(original_query)) > 0", name="original_not_blank"),
        CheckConstraint(
            "char_length(trim(standalone_query)) > 0",
            name="standalone_not_blank",
        ),
        Index(
            "ix_query_rewrites_workspace_conversation_source",
            "workspace_id",
            "conversation_id",
            "source_message_id",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_message_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    original_query: Mapped[str] = mapped_column(Text, nullable=False)
    standalone_query: Mapped[str] = mapped_column(Text, nullable=False)
    is_new_topic: Mapped[bool] = mapped_column(Boolean, nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(255))


class QueryRewriteInfluence(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One prior message that materially influenced a standalone query."""

    __tablename__ = "query_rewrite_influences"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id", "query_rewrite_id"],
            ["query_rewrites.workspace_id", "query_rewrites.conversation_id", "query_rewrites.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id", "message_id"],
            ["messages.workspace_id", "messages.conversation_id", "messages.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("query_rewrite_id", "message_id"),
        Index(
            "ix_query_rewrite_influences_workspace_rewrite",
            "workspace_id",
            "query_rewrite_id",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    query_rewrite_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    message_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)


class Citation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Page- and asset-traceable evidence attached to an assistant message."""

    __tablename__ = "citations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "message_id"],
            ["messages.workspace_id", "messages.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_page_id"],
            ["document_pages.workspace_id", "document_pages.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "asset_id"],
            ["assets.workspace_id", "assets.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("message_id", "ordinal"),
        CheckConstraint("ordinal > 0", name="ordinal_positive"),
        CheckConstraint(
            "document_page_id IS NOT NULL OR asset_id IS NOT NULL",
            name="source_present",
        ),
        Index("ix_citations_workspace_id_message_id", "workspace_id", "message_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    message_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_page_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    asset_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    quoted_text: Mapped[str | None] = mapped_column(Text)
    locator: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)


class AgentRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One resumable agent-graph execution."""

    __tablename__ = "agent_runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "triggered_by_message_id"],
            ["messages.workspace_id", "messages.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("workspace_id", "id"),
        CheckConstraint("char_length(trim(graph_version)) > 0", name="graph_version_not_blank"),
        Index("ix_agent_runs_workspace_id_status", "workspace_id", "status"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    triggered_by_message_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    status: Mapped[AgentRunStatus] = mapped_column(
        Enum(AgentRunStatus, name="agent_run_status"),
        nullable=False,
        default=AgentRunStatus.PENDING,
    )
    graph_version: Mapped[str] = mapped_column(String(100), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


class AgentStep(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One ordered, inspectable step inside an agent run."""

    __tablename__ = "agent_steps"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "agent_run_id"],
            ["agent_runs.workspace_id", "agent_runs.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("agent_run_id", "sequence_number"),
        CheckConstraint("sequence_number > 0", name="sequence_positive"),
        CheckConstraint("char_length(trim(name)) > 0", name="name_not_blank"),
        Index("ix_agent_steps_workspace_id_agent_run_id", "workspace_id", "agent_run_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[AgentStepStatus] = mapped_column(
        Enum(AgentStepStatus, name="agent_step_status"),
        nullable=False,
        default=AgentStepStatus.PENDING,
    )
    input_payload: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    output_payload: Mapped[dict[str, object] | None] = mapped_column(JSON)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


class Feedback(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One user's rating and optional comment for an answer message."""

    __tablename__ = "feedback"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "message_id"],
            ["messages.workspace_id", "messages.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["workspace_members.workspace_id", "workspace_members.user_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("message_id", "user_id"),
        CheckConstraint("rating IN (-1, 1)", name="rating_allowed"),
        Index("ix_feedback_workspace_id_message_id", "workspace_id", "message_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    message_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)


class RetrievalEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One immutable, measured retrieval request within a workspace."""

    __tablename__ = "retrieval_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "requested_by_user_id"],
            ["workspace_members.workspace_id", "workspace_members.user_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "agent_run_id"],
            ["agent_runs.workspace_id", "agent_runs.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id"),
        CheckConstraint("char_length(trim(query_text)) > 0", name="query_not_blank"),
        CheckConstraint("dense_candidate_count >= 0", name="dense_count_nonnegative"),
        CheckConstraint("sparse_candidate_count >= 0", name="sparse_count_nonnegative"),
        CheckConstraint("fused_candidate_count >= 0", name="fused_count_nonnegative"),
        CheckConstraint("reranked_candidate_count >= 0", name="reranked_count_nonnegative"),
        CheckConstraint("selected_candidate_count >= 0", name="selected_count_nonnegative"),
        CheckConstraint("consumed_tokens >= 0", name="consumed_tokens_nonnegative"),
        CheckConstraint("token_budget > 0", name="token_budget_positive"),
        CheckConstraint(
            "min_relevance_score >= 0 AND min_relevance_score <= 1",
            name="min_relevance_range",
        ),
        Index(
            "ix_retrieval_events_workspace_id_requested_by_created_at",
            "workspace_id",
            "requested_by_user_id",
            "created_at",
        ),
        Index(
            "ix_retrieval_events_workspace_id_agent_run_created_at",
            "workspace_id",
            "agent_run_id",
            "created_at",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    requested_by_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    selected_document_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    selected_version_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    modalities: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    decision: Mapped[RetrievalEventDecision] = mapped_column(
        Enum(RetrievalEventDecision, name="retrieval_event_decision"),
        nullable=False,
    )
    dense_model_version: Mapped[str] = mapped_column(String(255), nullable=False)
    sparse_model_version: Mapped[str] = mapped_column(String(255), nullable=False)
    reranker_model_version: Mapped[str] = mapped_column(String(255), nullable=False)
    dense_candidate_count: Mapped[int] = mapped_column(Integer, nullable=False)
    sparse_candidate_count: Mapped[int] = mapped_column(Integer, nullable=False)
    fused_candidate_count: Mapped[int] = mapped_column(Integer, nullable=False)
    reranked_candidate_count: Mapped[int] = mapped_column(Integer, nullable=False)
    selected_candidate_count: Mapped[int] = mapped_column(Integer, nullable=False)
    consumed_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    token_budget: Mapped[int] = mapped_column(Integer, nullable=False)
    min_relevance_score: Mapped[float] = mapped_column(Float, nullable=False)
    diagnostics: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)


class RetrievalHit(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One ordered reranked candidate captured without duplicating evidence text."""

    __tablename__ = "retrieval_hits"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "retrieval_event_id"],
            ["retrieval_events.workspace_id", "retrieval_events.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "retrieval_event_id",
            "point_id",
            name="uq_retrieval_hits_event_point",
        ),
        UniqueConstraint(
            "retrieval_event_id",
            "rerank_rank",
            name="uq_retrieval_hits_event_rerank_rank",
        ),
        CheckConstraint("modality IN ('text', 'visual')", name="modality_allowed"),
        CheckConstraint("fused_rank > 0", name="fused_rank_positive"),
        CheckConstraint("rerank_rank > 0", name="rerank_rank_positive"),
        CheckConstraint("dense_rank IS NULL OR dense_rank > 0", name="dense_rank_positive"),
        CheckConstraint("sparse_rank IS NULL OR sparse_rank > 0", name="sparse_rank_positive"),
        CheckConstraint(
            "selected_rank IS NULL OR selected_rank > 0", name="selected_rank_positive"
        ),
        CheckConstraint("rrf_score > 0", name="rrf_score_positive"),
        CheckConstraint(
            "rerank_score >= 0 AND rerank_score <= 1",
            name="rerank_score_range",
        ),
        CheckConstraint(
            "(selected AND selected_rank IS NOT NULL) OR (NOT selected AND selected_rank IS NULL)",
            name="selection_consistent",
        ),
        Index(
            "ix_retrieval_hits_workspace_id_event_rerank_rank",
            "workspace_id",
            "retrieval_event_id",
            "rerank_rank",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    retrieval_event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    point_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    evidence_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    parent_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_page_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    modality: Mapped[str] = mapped_column(String(20), nullable=False)
    dense_rank: Mapped[int | None] = mapped_column(Integer)
    sparse_rank: Mapped[int | None] = mapped_column(Integer)
    fused_rank: Mapped[int] = mapped_column(Integer, nullable=False)
    rerank_rank: Mapped[int] = mapped_column(Integer, nullable=False)
    selected_rank: Mapped[int | None] = mapped_column(Integer)
    dense_score: Mapped[float | None] = mapped_column(Float)
    sparse_score: Mapped[float | None] = mapped_column(Float)
    rrf_score: Mapped[float] = mapped_column(Float, nullable=False)
    rerank_score: Mapped[float] = mapped_column(Float, nullable=False)
    selected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    payload_snapshot: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
