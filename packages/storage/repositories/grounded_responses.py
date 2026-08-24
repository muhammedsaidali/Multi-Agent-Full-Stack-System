"""Atomic persistence of verified answers and auditable source citations."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.domain import (
    Citation,
    Document,
    DocumentPage,
    DocumentVersion,
    EntityNotFoundError,
    Message,
    MessageRole,
    UploadStatus,
    VisualAsset,
)
from packages.generation import GroundedGenerationResult, VerifiedCitation
from packages.storage.repositories.conversations import ConversationRepository


class CitationSourceError(ValueError):
    """A verified locator no longer resolves to an active workspace-owned source."""


@dataclass(frozen=True, slots=True)
class GroundedResponsePersistenceResult:
    """One assistant message and its ordered durable citations."""

    message: Message
    citations: tuple[Citation, ...]


@dataclass(frozen=True, slots=True)
class _ResolvedCitation:
    verified: VerifiedCitation
    asset_id: UUID | None


class GroundedResponseRepository:
    """Persist only deterministically verified answer locators."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def persist(
        self,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        result: GroundedGenerationResult,
        model_name: str | None,
    ) -> GroundedResponsePersistenceResult:
        """Validate every source before inserting the message and citations."""

        ConversationRepository(self._session).get(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        resolved = tuple(
            self._resolve_source(workspace_id=workspace_id, citation=citation)
            for citation in result.citations
        )
        message = ConversationRepository(self._session).add_message(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            role=MessageRole.ASSISTANT,
            content=result.answer,
            model_name=model_name,
        )
        citations = tuple(
            Citation(
                workspace_id=workspace_id,
                message_id=message.id,
                document_page_id=item.verified.document_page_id,
                asset_id=item.asset_id,
                ordinal=ordinal,
                quoted_text=item.verified.quoted_text,
                locator=_locator(item.verified),
            )
            for ordinal, item in enumerate(resolved, start=1)
        )
        self._session.add_all(citations)
        self._session.flush()
        return GroundedResponsePersistenceResult(message=message, citations=citations)

    def list_citations(self, *, workspace_id: UUID, message_id: UUID) -> list[Citation]:
        """Return historical citations without hiding soft-deleted source documents."""

        message = self._session.scalar(
            select(Message).where(
                Message.workspace_id == workspace_id,
                Message.id == message_id,
            )
        )
        if message is None:
            raise EntityNotFoundError("message")
        return list(
            self._session.scalars(
                select(Citation)
                .where(
                    Citation.workspace_id == workspace_id,
                    Citation.message_id == message_id,
                )
                .order_by(Citation.ordinal)
            )
        )

    def _resolve_source(
        self,
        *,
        workspace_id: UUID,
        citation: VerifiedCitation,
    ) -> _ResolvedCitation:
        document = self._session.scalar(
            select(Document).where(
                Document.workspace_id == workspace_id,
                Document.id == citation.document_id,
                Document.deleted_at.is_(None),
            )
        )
        if document is None:
            raise CitationSourceError("citation document is deleted or unavailable")
        version = self._session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.workspace_id == workspace_id,
                DocumentVersion.id == citation.document_version_id,
                DocumentVersion.document_id == citation.document_id,
                DocumentVersion.upload_status != UploadStatus.DELETED,
            )
        )
        if version is None:
            raise CitationSourceError("citation document version is deleted or unavailable")
        if citation.document_page_id is not None:
            page = self._session.scalar(
                select(DocumentPage).where(
                    DocumentPage.workspace_id == workspace_id,
                    DocumentPage.id == citation.document_page_id,
                    DocumentPage.document_version_id == citation.document_version_id,
                    DocumentPage.page_number == citation.page_number,
                )
            )
            if page is None:
                raise CitationSourceError("citation page locator is invalid")
        asset_id: UUID | None = None
        if citation.visual_asset_id is not None:
            visual = self._session.scalar(
                select(VisualAsset).where(
                    VisualAsset.workspace_id == workspace_id,
                    VisualAsset.id == citation.visual_asset_id,
                    VisualAsset.document_version_id == citation.document_version_id,
                    VisualAsset.document_page_id == citation.document_page_id,
                )
            )
            if visual is None:
                raise CitationSourceError("citation visual asset is invalid")
            asset_id = visual.original_asset_id
        if citation.document_page_id is None and asset_id is None:
            raise CitationSourceError("citation requires a page or retained visual asset")
        return _ResolvedCitation(verified=citation, asset_id=asset_id)


def _locator(citation: VerifiedCitation) -> dict[str, object]:
    return {
        "evidence_id": str(citation.evidence_id),
        "point_id": str(citation.point_id),
        "document_id": str(citation.document_id),
        "document_version_id": str(citation.document_version_id),
        "document_page_id": (
            str(citation.document_page_id) if citation.document_page_id is not None else None
        ),
        "page_number": citation.page_number,
        "child_chunk_id": (
            str(citation.child_chunk_id) if citation.child_chunk_id is not None else None
        ),
        "visual_asset_id": (
            str(citation.visual_asset_id) if citation.visual_asset_id is not None else None
        ),
        "modality": citation.modality,
        "claim_numbers": list(citation.claim_numbers),
        "conflict_numbers": list(citation.conflict_numbers),
    }
