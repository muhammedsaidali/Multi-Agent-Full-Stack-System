"""Phase 06 deterministic parent-child chunking tests."""

from __future__ import annotations

import hashlib
from uuid import uuid4

import pytest

from packages.domain import PageExtractionMethod
from packages.ingestion import (
    ParentChildDocumentChunker,
    ParsedDocument,
    ParsedPage,
)


def make_document(*texts: str) -> ParsedDocument:
    workspace_id = uuid4()
    document_id = uuid4()
    version_id = uuid4()
    pages = tuple(
        ParsedPage(
            workspace_id=workspace_id,
            document_id=document_id,
            document_version_id=version_id,
            page_number=page_number,
            raw_text=text,
            normalized_text=text,
            width_points=612,
            height_points=792,
            extraction_method=(PageExtractionMethod.TEXT if text else PageExtractionMethod.EMPTY),
            text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            parser_version="pdf-v1",
            needs_ocr=False,
            metadata={},
        )
        for page_number, text in enumerate(texts, start=1)
    )
    return ParsedDocument(
        workspace_id=workspace_id,
        document_id=document_id,
        document_version_id=version_id,
        parser_version="pdf-v1",
        pages=pages,
    )


def make_chunker(
    *,
    parent_max: int = 100,
    child_max: int = 45,
    overlap: int = 8,
) -> ParentChildDocumentChunker:
    return ParentChildDocumentChunker(
        chunker_version="parent-child-v1",
        parent_max_characters=parent_max,
        child_max_characters=child_max,
        child_overlap_characters=overlap,
    )


def test_chunks_map_to_exact_version_page_parent_and_source_offsets() -> None:
    document = make_document(
        "First paragraph contains enough words for splitting.\n\n"
        "Second paragraph remains on the same source page.",
        "Another page must never share a parent with page one.",
    )

    result = make_chunker(parent_max=70, child_max=32).chunk(document)

    parents_by_id = {parent.stable_id: parent for parent in result.parents}
    assert len(parents_by_id) == len(result.parents)
    assert {parent.page_number for parent in result.parents} == {1, 2}
    for parent in result.parents:
        source = document.pages[parent.page_number - 1].normalized_text
        assert parent.content == source[parent.start_offset : parent.end_offset]
        assert len(parent.content) <= 70
        assert parent.document_version_id == document.document_version_id
    for child in result.children:
        parent = parents_by_id[child.parent_stable_id]
        source = document.pages[child.page_number - 1].normalized_text
        assert child.content == source[child.start_offset : child.end_offset]
        assert len(child.content) <= 32
        assert parent.page_number == child.page_number
        assert parent.start_offset <= child.start_offset < child.end_offset <= parent.end_offset


def test_reprocessing_is_idempotent_and_version_changes_identity() -> None:
    document = make_document("Stable content creates stable identities across retries.")
    chunker = make_chunker()

    first = chunker.chunk(document)
    second = chunker.chunk(document)

    assert first == second
    other_version = make_document("Stable content creates stable identities across retries.")
    assert first.parents[0].stable_id != chunker.chunk(other_version).parents[0].stable_id


def test_empty_pages_emit_no_retrievable_chunks() -> None:
    result = make_chunker().chunk(make_document("", "   \n\n "))

    assert result.parents == ()
    assert result.children == ()


def test_unicode_content_is_preserved_without_byte_based_splitting() -> None:
    text = "مرحبا بالعالم. 数据处理保留字符。 Café naïve 🚀. " * 4

    result = make_chunker(parent_max=55, child_max=28, overlap=5).chunk(make_document(text))

    assert result.parents
    assert all(len(parent.content) <= 55 for parent in result.parents)
    assert all(len(child.content) <= 28 for child in result.children)
    assert "数据" in "".join(parent.content for parent in result.parents)
    assert "🚀" in "".join(parent.content for parent in result.parents)


def test_child_overlap_never_stalls_and_retains_context() -> None:
    text = "one two three four five six seven eight nine ten eleven twelve"
    result = make_chunker(parent_max=200, child_max=20, overlap=6).chunk(make_document(text))

    children = result.children
    assert len(children) > 1
    assert all(
        children[index].start_offset < children[index - 1].end_offset
        for index in range(1, len(children))
    )
    assert all(
        children[index].start_offset > children[index - 1].start_offset
        for index in range(1, len(children))
    )


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"chunker_version": " "}, "chunker_version must not be blank"),
        ({"parent_max_characters": 0}, "parent_max_characters must be positive"),
        ({"child_max_characters": 0}, "child_max_characters must be positive"),
        (
            {"parent_max_characters": 10, "child_max_characters": 11},
            "child_max_characters cannot exceed parent_max_characters",
        ),
        ({"child_overlap_characters": -1}, "cannot be negative"),
        (
            {"child_max_characters": 10, "child_overlap_characters": 10},
            "must be smaller",
        ),
    ],
)
def test_chunker_rejects_invalid_configuration(kwargs: dict[str, object], message: str) -> None:
    values: dict[str, object] = {
        "chunker_version": "parent-child-v1",
        "parent_max_characters": 100,
        "child_max_characters": 45,
        "child_overlap_characters": 8,
    }
    values.update(kwargs)

    with pytest.raises(ValueError, match=message):
        ParentChildDocumentChunker(**values)  # type: ignore[arg-type]
