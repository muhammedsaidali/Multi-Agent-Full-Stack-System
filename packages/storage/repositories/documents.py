"""Workspace-scoped document persistence and soft deletion."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.domain import (
    Document,
    DocumentVersion,
    EntityNotFoundError,
    WorkspaceAccessError,
    WorkspaceMember,
)
from packages.storage.repositories.workspaces import WorkspaceRepository


class DocumentRepository:
    """Persist documents without exposing cross-workspace records."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create(
        self,
        *,
        workspace_id: UUID,
        created_by_user_id: UUID,
        title: str,
        source_filename: str | None = None,
        media_type: str | None = None,
    ) -> Document:
        """Create a document only for an existing workspace member."""

        WorkspaceRepository(self._session).get(workspace_id)
        membership = self._session.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == created_by_user_id,
            )
        )
        if membership is None:
            raise WorkspaceAccessError
        normalized_title = title.strip()
        if not normalized_title:
            raise ValueError("document title must not be empty")
        document = Document(
            workspace_id=workspace_id,
            created_by_user_id=created_by_user_id,
            title=normalized_title,
            source_filename=source_filename.strip() if source_filename else None,
            media_type=media_type.strip() if media_type else None,
        )
        self._session.add(document)
        self._session.flush()
        return document

    def get(
        self,
        *,
        workspace_id: UUID,
        document_id: UUID,
        include_deleted: bool = False,
    ) -> Document:
        """Return a document only through its owning workspace boundary."""

        statement = select(Document).where(
            Document.workspace_id == workspace_id,
            Document.id == document_id,
        )
        if not include_deleted:
            statement = statement.where(Document.deleted_at.is_(None))
        document = self._session.scalar(statement)
        if document is None:
            raise EntityNotFoundError("document")
        return document

    def list(self, workspace_id: UUID) -> list[Document]:
        """List non-deleted documents from exactly one workspace."""

        return list(
            self._session.scalars(
                select(Document)
                .where(
                    Document.workspace_id == workspace_id,
                    Document.deleted_at.is_(None),
                )
                .order_by(Document.created_at, Document.id)
            )
        )

    def get_current_version(self, *, workspace_id: UUID, document_id: UUID) -> DocumentVersion:
        """Return the current immutable version for one active document."""

        document = self.get(workspace_id=workspace_id, document_id=document_id)
        version = self._session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.workspace_id == workspace_id,
                DocumentVersion.document_id == document.id,
                DocumentVersion.version_number == document.current_version_number,
            )
        )
        if version is None:
            raise EntityNotFoundError("document version")
        return version

    def soft_delete(self, *, workspace_id: UUID, document_id: UUID) -> Document:
        """Hide a document while retaining it for audit and restoration."""

        document = self.get(workspace_id=workspace_id, document_id=document_id)
        document.deleted_at = datetime.now(UTC)
        self._session.flush()
        return document

    def restore(self, *, workspace_id: UUID, document_id: UUID) -> Document:
        """Restore a previously soft-deleted document."""

        document = self.get(
            workspace_id=workspace_id,
            document_id=document_id,
            include_deleted=True,
        )
        document.deleted_at = None
        self._session.flush()
        return document
