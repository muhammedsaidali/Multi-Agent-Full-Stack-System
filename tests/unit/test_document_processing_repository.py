"""Phase 06 atomic and idempotent derived-document persistence tests."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import replace
from sqlite3 import Connection as SQLiteConnection

import pytest
from sqlalchemy import Engine, create_engine, event, func, select

from packages.domain import (
    Asset,
    AssetKind,
    Base,
    DocumentChildChunk,
    DocumentPage,
    DocumentParentChunk,
    PageExtractionMethod,
)
from packages.ingestion import (
    ParentChildDocumentChunker,
    ParsedDocument,
    ParsedPage,
    PreparedAsset,
)
from packages.storage import (
    InMemoryObjectStorage,
    UploadService,
    create_session_factory,
    session_scope,
)
from packages.storage.repositories import (
    DocumentProcessingRepository,
    UserRepository,
    WorkspaceRepository,
)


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


def seed_document(engine: Engine, *texts: str) -> ParsedDocument:
    factory = create_session_factory(engine)
    storage = InMemoryObjectStorage(bucket="tests", signing_key=b"test-key")
    with session_scope(factory) as session:
        user = UserRepository(session).create(email="processor@example.com", display_name="Worker")
        workspace = WorkspaceRepository(session).create_with_owner(
            owner_user_id=user.id,
            name="Processing",
        )
        uploaded = UploadService(session, storage, max_bytes=1024).upload_document(
            workspace_id=workspace.id,
            user_id=user.id,
            title="Traceable",
            original_filename="traceable.pdf",
            declared_content_type="application/pdf",
            data=b"%PDF-1.7\nsource",
        )
    pages = tuple(
        ParsedPage(
            workspace_id=workspace.id,
            document_id=uploaded.document.id,
            document_version_id=uploaded.version.id,
            page_number=number,
            raw_text=text,
            normalized_text=text,
            width_points=612,
            height_points=792,
            extraction_method=PageExtractionMethod.TEXT,
            text_sha256=hashlib.sha256(text.encode()).hexdigest(),
            parser_version="pdf-v1",
            needs_ocr=False,
            metadata={"source": "unit"},
        )
        for number, text in enumerate(texts, start=1)
    )
    return ParsedDocument(
        workspace_id=workspace.id,
        document_id=uploaded.document.id,
        document_version_id=uploaded.version.id,
        parser_version="pdf-v1",
        pages=pages,
    )


def chunk(document: ParsedDocument):  # type: ignore[no-untyped-def]
    return ParentChildDocumentChunker(
        chunker_version="parent-child-v1",
        parent_max_characters=80,
        child_max_characters=32,
        child_overlap_characters=5,
    ).chunk(document)


def test_replace_persists_exact_page_parent_child_graph(database_engine: Engine) -> None:
    parsed = seed_document(
        database_engine,
        "First page has enough traceable words to produce children.",
        "Second page remains completely separate from the first.",
    )
    prepared = chunk(parsed)
    asset = PreparedAsset(
        workspace_id=parsed.workspace_id,
        document_id=parsed.document_id,
        document_version_id=parsed.document_version_id,
        page_number=1,
        kind=AssetKind.PAGE_IMAGE,
        object_key="derived/page-1.png",
        media_type="image/png",
        sha256="1" * 64,
        size_bytes=128,
    )
    factory = create_session_factory(database_engine)

    with session_scope(factory) as session:
        result = DocumentProcessingRepository(session).replace(
            parsed=parsed,
            chunked=prepared,
            assets=(asset,),
        )

    assert result.page_count == 2
    assert result.parent_count == len(prepared.parents)
    assert result.child_count == len(prepared.children)
    assert result.asset_count == 1
    with session_scope(factory) as session:
        pages = {page.id: page for page in session.scalars(select(DocumentPage))}
        parents = {parent.id: parent for parent in session.scalars(select(DocumentParentChunk))}
        children = list(session.scalars(select(DocumentChildChunk)))
        stored_asset = session.scalar(select(Asset))
        assert stored_asset is not None
        assert stored_asset.document_page_id in pages
        assert pages[stored_asset.document_page_id].page_number == 1
        assert len(children) == len(prepared.children)
        for child in children:
            parent = parents[child.parent_chunk_id]
            page = pages[child.document_page_id]
            assert parent.document_page_id == page.id
            assert child.workspace_id == parent.workspace_id == page.workspace_id
            assert child.document_version_id == parent.document_version_id


def test_reprocessing_replaces_rows_without_duplicates_and_keeps_stable_ids(
    database_engine: Engine,
) -> None:
    parsed = seed_document(database_engine, "Repeatable content must not duplicate derived rows.")
    prepared = chunk(parsed)
    factory = create_session_factory(database_engine)

    with session_scope(factory) as session:
        repository = DocumentProcessingRepository(session)
        repository.replace(parsed=parsed, chunked=prepared)
        first_ids = set(session.scalars(select(DocumentChildChunk.stable_id)))
        repository.replace(parsed=parsed, chunked=prepared)

    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(DocumentPage)) == 1
        assert session.scalar(select(func.count()).select_from(DocumentParentChunk)) == len(
            prepared.parents
        )
        assert session.scalar(select(func.count()).select_from(DocumentChildChunk)) == len(
            prepared.children
        )
        assert set(session.scalars(select(DocumentChildChunk.stable_id))) == first_ids


def test_invalid_graph_is_rejected_before_existing_rows_are_replaced(
    database_engine: Engine,
) -> None:
    parsed = seed_document(
        database_engine, "Existing graph must survive invalid replacement input."
    )
    prepared = chunk(parsed)
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        DocumentProcessingRepository(session).replace(parsed=parsed, chunked=prepared)

    invalid_child = replace(prepared.children[0], parent_stable_id="missing")
    invalid = replace(prepared, children=(invalid_child, *prepared.children[1:]))
    with (
        pytest.raises(ValueError, match="unknown parent"),
        session_scope(factory) as session,
    ):
        DocumentProcessingRepository(session).replace(parsed=parsed, chunked=invalid)

    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(DocumentPage)) == 1
        assert session.scalar(select(func.count()).select_from(DocumentChildChunk)) == len(
            prepared.children
        )


def test_empty_reprocessing_removes_obsolete_retrieval_rows(database_engine: Engine) -> None:
    parsed = seed_document(database_engine, "Content initially creates retrievable chunks.")
    factory = create_session_factory(database_engine)
    with session_scope(factory) as session:
        DocumentProcessingRepository(session).replace(parsed=parsed, chunked=chunk(parsed))

    empty_page = replace(
        parsed.pages[0],
        raw_text="",
        normalized_text="",
        extraction_method=PageExtractionMethod.EMPTY,
        text_sha256=hashlib.sha256(b"").hexdigest(),
    )
    empty = replace(parsed, pages=(empty_page,))
    with session_scope(factory) as session:
        result = DocumentProcessingRepository(session).replace(parsed=empty, chunked=chunk(empty))

    assert result.page_count == 1
    assert result.parent_count == 0
    assert result.child_count == 0
    with session_scope(factory) as session:
        assert session.scalar(select(func.count()).select_from(DocumentPage)) == 1
        assert session.scalar(select(func.count()).select_from(DocumentParentChunk)) == 0
        assert session.scalar(select(func.count()).select_from(DocumentChildChunk)) == 0
