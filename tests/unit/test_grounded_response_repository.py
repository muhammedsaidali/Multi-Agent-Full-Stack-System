"""Phase 09 atomic answer, page/asset citation, and deletion-audit persistence tests."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from sqlite3 import Connection as SQLiteConnection
from uuid import UUID

import pytest
from sqlalchemy import Engine, create_engine, event, func, select

from packages.domain import (
    Asset,
    AssetKind,
    Base,
    Citation,
    DocumentPage,
    DocumentVersion,
    Message,
    UploadStatus,
    VisualAsset,
    VisualAssetType,
    VisualProcessingStatus,
)
from packages.generation import (
    CitedClaim,
    GroundedGenerationDecision,
    GroundedGenerationResult,
    VerifiedCitation,
)
from packages.retrieval import RetrievalDecision
from packages.storage import create_session_factory, session_scope
from packages.storage.repositories import (
    CitationSourceError,
    ConversationRepository,
    DocumentRepository,
    GroundedResponseRepository,
    UserRepository,
    WorkspaceRepository,
)


@dataclass(frozen=True, slots=True)
class SeededSources:
    workspace_id: UUID
    conversation_id: UUID
    document_id: UUID
    version_id: UUID
    page_id: UUID
    visual_id: UUID
    original_asset_id: UUID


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


def _seed(engine: Engine, *, suffix: str = "") -> SeededSources:
    factory = create_session_factory(engine)
    with session_scope(factory) as session:
        user = UserRepository(session).create(
            email=f"owner{suffix}@example.com",
            display_name=f"Owner {suffix}".strip(),
        )
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id,
            name="Grounded",
        )
        document = DocumentRepository(session).create(
            workspace_id=workspace.id,
            created_by_user_id=user.id,
            title="Policy",
            media_type="application/pdf",
        )
        version = DocumentVersion(
            workspace_id=workspace.id,
            document_id=document.id,
            version_number=1,
            object_key="source/policy.pdf",
            original_filename="policy.pdf",
            media_type="application/pdf",
            sha256="1" * 64,
            size_bytes=100,
            upload_status=UploadStatus.READY,
        )
        session.add(version)
        session.flush()
        page = DocumentPage(
            workspace_id=workspace.id,
            document_version_id=version.id,
            page_number=4,
            normalized_text="Five failed sign-ins lock the account.",
            text_length=40,
            text_sha256=hashlib.sha256(b"page").hexdigest(),
            parser_version="parser-v1",
        )
        source = Asset(
            workspace_id=workspace.id,
            document_version_id=version.id,
            kind=AssetKind.SOURCE,
            object_key="source/diagram.png",
            media_type="image/png",
            sha256="2" * 64,
            size_bytes=80,
        )
        session.add_all((page, source))
        session.flush()
        visual = VisualAsset(
            workspace_id=workspace.id,
            document_version_id=version.id,
            original_asset_id=source.id,
            visual_type=VisualAssetType.DIAGRAM,
            status=VisualProcessingStatus.READY,
            sha256=source.sha256,
            media_type=source.media_type,
            vision_description="A diagram shows the account-lock flow.",
            processor_version="visual-v1",
        )
        session.add(visual)
        conversation = ConversationRepository(session).create(
            workspace_id=workspace.id,
            created_by_user_id=user.id,
            title="Question",
        )
        session.flush()
        return SeededSources(
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            document_id=document.id,
            version_id=version.id,
            page_id=page.id,
            visual_id=visual.id,
            original_asset_id=source.id,
        )


def _result(source: SeededSources, *, visual: bool = False) -> GroundedGenerationResult:
    evidence_id = source.visual_id if visual else UUID("70000000-0000-0000-0000-000000000001")
    claim = CitedClaim(
        claim="Five failed sign-ins lock the account.",
        evidence_ids=(evidence_id,),
    )
    citation = VerifiedCitation(
        evidence_id=evidence_id,
        point_id=evidence_id,
        document_id=source.document_id,
        document_version_id=source.version_id,
        document_page_id=None if visual else source.page_id,
        page_number=None if visual else 4,
        child_chunk_id=None if visual else evidence_id,
        visual_asset_id=source.visual_id if visual else None,
        modality="visual" if visual else "text",
        quoted_text=(
            "A diagram shows the account-lock flow."
            if visual
            else "Five failed sign-ins lock the account."
        ),
        claim_numbers=(1,),
    )
    return GroundedGenerationResult(
        decision=GroundedGenerationDecision.ANSWERED,
        answer="Five failed sign-ins lock the account.",
        cited_claims=(claim,),
        citations=(citation,),
        confidence=0.96,
        generation_attempts=1,
        retrieval_decision=RetrievalDecision.ACCEPTED,
    )


def test_answer_and_page_citation_are_persisted_together(database_engine: Engine) -> None:
    seeded = _seed(database_engine)
    factory = create_session_factory(database_engine)

    with session_scope(factory) as session:
        persisted = GroundedResponseRepository(session).persist(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            result=_result(seeded),
            model_name="grounded-test-v1",
        )
        message_id = persisted.message.id
        assert len(persisted.citations) == 1
        assert persisted.citations[0].document_page_id == seeded.page_id
        assert persisted.citations[0].locator["page_number"] == 4

    with session_scope(factory) as session:
        citations = GroundedResponseRepository(session).list_citations(
            workspace_id=seeded.workspace_id,
            message_id=message_id,
        )
        assert [citation.ordinal for citation in citations] == [1]
        assert citations[0].locator["evidence_id"] == "70000000-0000-0000-0000-000000000001"


def test_standalone_visual_citation_resolves_to_retained_asset(database_engine: Engine) -> None:
    seeded = _seed(database_engine)
    factory = create_session_factory(database_engine)

    with session_scope(factory) as session:
        persisted = GroundedResponseRepository(session).persist(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            result=_result(seeded, visual=True),
            model_name="grounded-test-v1",
        )

        assert persisted.citations[0].document_page_id is None
        assert persisted.citations[0].asset_id == seeded.original_asset_id
        assert persisted.citations[0].locator["visual_asset_id"] == str(seeded.visual_id)


def test_cross_workspace_citation_is_rejected_before_answer_persistence(
    database_engine: Engine,
) -> None:
    """TC-14.3: a valid locator from another tenant cannot become a citation."""

    local = _seed(database_engine, suffix="-local")
    foreign = _seed(database_engine, suffix="-foreign")
    factory = create_session_factory(database_engine)
    with (
        session_scope(factory) as session,
        pytest.raises(CitationSourceError, match="deleted or unavailable"),
    ):
        GroundedResponseRepository(session).persist(
            workspace_id=local.workspace_id,
            conversation_id=local.conversation_id,
            result=_result(foreign),
            model_name="grounded-test-v1",
        )

    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(Message)) == 0
        assert session.scalar(select(func.count()).select_from(Citation)) == 0


def test_deleted_source_keeps_history_but_cannot_support_a_new_message(
    database_engine: Engine,
) -> None:
    seeded = _seed(database_engine)
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        first = GroundedResponseRepository(session).persist(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            result=_result(seeded),
            model_name="grounded-test-v1",
        )
        message_id = first.message.id
    with session_scope(factory) as session:
        DocumentRepository(session).soft_delete(
            workspace_id=seeded.workspace_id,
            document_id=seeded.document_id,
        )
    with session_scope(factory) as session:
        historical = GroundedResponseRepository(session).list_citations(
            workspace_id=seeded.workspace_id,
            message_id=message_id,
        )
        assert len(historical) == 1
        with pytest.raises(CitationSourceError, match="deleted or unavailable"):
            GroundedResponseRepository(session).persist(
                workspace_id=seeded.workspace_id,
                conversation_id=seeded.conversation_id,
                result=_result(seeded),
                model_name="grounded-test-v1",
            )

    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(Message)) == 1
        assert session.scalar(select(func.count()).select_from(Citation)) == 1


def test_refusal_message_persists_without_citations(database_engine: Engine) -> None:
    seeded = _seed(database_engine)
    refusal = GroundedGenerationResult(
        decision=GroundedGenerationDecision.INSUFFICIENT_EVIDENCE,
        answer="The permitted documents do not contain enough evidence to answer this question.",
        unanswered_parts=("What is the lunar dragon allowance?",),
        retrieval_decision=RetrievalDecision.EMPTY,
    )

    with session_scope(create_session_factory(database_engine)) as session:
        persisted = GroundedResponseRepository(session).persist(
            workspace_id=seeded.workspace_id,
            conversation_id=seeded.conversation_id,
            result=refusal,
            model_name=None,
        )

        assert persisted.citations == ()
        assert persisted.message.model_name is None
