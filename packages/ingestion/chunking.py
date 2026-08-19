"""Deterministic structure-aware parent-child document chunking."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from packages.ingestion.parsers import ParsedDocument, ParsedPage


@dataclass(frozen=True, slots=True)
class PreparedParentChunk:
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    page_number: int
    stable_id: str
    ordinal: int
    content: str
    start_offset: int
    end_offset: int
    parser_version: str
    chunker_version: str


@dataclass(frozen=True, slots=True)
class PreparedChildChunk:
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    page_number: int
    parent_stable_id: str
    stable_id: str
    ordinal: int
    content: str
    start_offset: int
    end_offset: int
    parser_version: str
    chunker_version: str


@dataclass(frozen=True, slots=True)
class ChunkedDocument:
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    parser_version: str
    chunker_version: str
    parents: tuple[PreparedParentChunk, ...]
    children: tuple[PreparedChildChunk, ...]


class DocumentChunker(Protocol):
    def chunk(self, document: ParsedDocument) -> ChunkedDocument:
        """Create retrievable chunks with exact source traceability."""


class ParentChildDocumentChunker:
    """Split each page independently at structural boundaries."""

    def __init__(
        self,
        *,
        chunker_version: str,
        parent_max_characters: int,
        child_max_characters: int,
        child_overlap_characters: int,
    ) -> None:
        if not chunker_version.strip():
            raise ValueError("chunker_version must not be blank")
        if parent_max_characters <= 0:
            raise ValueError("parent_max_characters must be positive")
        if child_max_characters <= 0:
            raise ValueError("child_max_characters must be positive")
        if child_max_characters > parent_max_characters:
            raise ValueError("child_max_characters cannot exceed parent_max_characters")
        if child_overlap_characters < 0:
            raise ValueError("child_overlap_characters cannot be negative")
        if child_overlap_characters >= child_max_characters:
            raise ValueError("child_overlap_characters must be smaller than child_max_characters")
        self._chunker_version = chunker_version
        self._parent_max_characters = parent_max_characters
        self._child_max_characters = child_max_characters
        self._child_overlap_characters = child_overlap_characters

    def chunk(self, document: ParsedDocument) -> ChunkedDocument:
        parents: list[PreparedParentChunk] = []
        children: list[PreparedChildChunk] = []
        for page in document.pages:
            page_parents, page_children = self._chunk_page(page)
            parents.extend(page_parents)
            children.extend(page_children)
        return ChunkedDocument(
            workspace_id=document.workspace_id,
            document_id=document.document_id,
            document_version_id=document.document_version_id,
            parser_version=document.parser_version,
            chunker_version=self._chunker_version,
            parents=tuple(parents),
            children=tuple(children),
        )

    def _chunk_page(
        self,
        page: ParsedPage,
    ) -> tuple[list[PreparedParentChunk], list[PreparedChildChunk]]:
        text = page.normalized_text
        if not text.strip():
            return [], []
        parent_ranges = _split_ranges(text, 0, len(text), self._parent_max_characters)
        parents: list[PreparedParentChunk] = []
        children: list[PreparedChildChunk] = []
        for parent_ordinal, (parent_start, parent_end) in enumerate(parent_ranges):
            parent_content = text[parent_start:parent_end]
            parent_id = _stable_id(
                page,
                kind="parent",
                ordinal=parent_ordinal,
                start_offset=parent_start,
                end_offset=parent_end,
                content=parent_content,
                chunker_version=self._chunker_version,
            )
            parent = PreparedParentChunk(
                workspace_id=page.workspace_id,
                document_id=page.document_id,
                document_version_id=page.document_version_id,
                page_number=page.page_number,
                stable_id=parent_id,
                ordinal=parent_ordinal,
                content=parent_content,
                start_offset=parent_start,
                end_offset=parent_end,
                parser_version=page.parser_version,
                chunker_version=self._chunker_version,
            )
            parents.append(parent)
            child_ranges = _split_ranges(
                text,
                parent_start,
                parent_end,
                self._child_max_characters,
                overlap=self._child_overlap_characters,
            )
            for child_ordinal, (child_start, child_end) in enumerate(child_ranges):
                child_content = text[child_start:child_end]
                children.append(
                    PreparedChildChunk(
                        workspace_id=page.workspace_id,
                        document_id=page.document_id,
                        document_version_id=page.document_version_id,
                        page_number=page.page_number,
                        parent_stable_id=parent_id,
                        stable_id=_stable_id(
                            page,
                            kind="child",
                            ordinal=child_ordinal,
                            start_offset=child_start,
                            end_offset=child_end,
                            content=child_content,
                            chunker_version=self._chunker_version,
                            parent_stable_id=parent_id,
                        ),
                        ordinal=child_ordinal,
                        content=child_content,
                        start_offset=child_start,
                        end_offset=child_end,
                        parser_version=page.parser_version,
                        chunker_version=self._chunker_version,
                    )
                )
        return parents, children


def _split_ranges(
    text: str,
    start: int,
    end: int,
    limit: int,
    *,
    overlap: int = 0,
) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    cursor = _skip_whitespace(text, start, end)
    while cursor < end:
        hard_end = min(cursor + limit, end)
        chunk_end = end if hard_end == end else _preferred_break(text, cursor, hard_end)
        chunk_end = _trim_end(text, cursor, chunk_end)
        if chunk_end <= cursor:
            chunk_end = hard_end
        ranges.append((cursor, chunk_end))
        if chunk_end >= end:
            break
        next_cursor = max(cursor + 1, chunk_end - overlap)
        cursor = _skip_whitespace(text, next_cursor, end)
    return ranges


def _preferred_break(text: str, start: int, hard_end: int) -> int:
    minimum = start + max(1, (hard_end - start) // 2)
    window = text[minimum:hard_end]
    for boundary in ("\n\n", "\n", ". ", "? ", "! ", "; ", " "):
        index = window.rfind(boundary)
        if index >= 0:
            return minimum + index + len(boundary.rstrip())
    return hard_end


def _skip_whitespace(text: str, start: int, end: int) -> int:
    while start < end and text[start].isspace():
        start += 1
    return start


def _trim_end(text: str, start: int, end: int) -> int:
    while end > start and text[end - 1].isspace():
        end -= 1
    return end


def _stable_id(
    page: ParsedPage,
    *,
    kind: str,
    ordinal: int,
    start_offset: int,
    end_offset: int,
    content: str,
    chunker_version: str,
    parent_stable_id: str = "",
) -> str:
    identity = "\x1f".join(
        (
            str(page.workspace_id),
            str(page.document_version_id),
            str(page.page_number),
            kind,
            str(ordinal),
            str(start_offset),
            str(end_offset),
            page.parser_version,
            chunker_version,
            parent_stable_id,
            content,
        )
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()
