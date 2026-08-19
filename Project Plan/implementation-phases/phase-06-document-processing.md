# Phase 06 - Document Processing

Status: `Ready for review`
Branch: `phase-06/document-processing`  
Depends on: Phase 05 complete

## Outcome

Every processed text chunk is stable, structurally meaningful, and traceable to its document version and page.

## Scope

- Parse text with document/version/page IDs, dimensions, and extraction method.
- Detect low-text pages and OCR only where required; extract tables and page images separately.
- Normalize without destroying structure; implement configurable parent-child chunking and stable chunk IDs.
- Persist page/parent/child relationships, offsets where possible, and parser/chunker versions.

## Required verification

- TC-6.1 text PDF; TC-6.2 scanned PDF; TC-6.3 mixed PDF.
- TC-6.4 page traceability; TC-6.5 parent-child consistency; TC-6.6 empty page.
- TC-6.7 table extraction; TC-6.8 reprocessing idempotency.
- TC-6.9 chunk-size limits; TC-6.10 Unicode/non-English content.

## Exit gate

Every retrievable chunk maps to exactly one valid parent and exact source document version/page.

## Explicitly deferred

No final image reasoning, Qdrant ranking, generation, or agents.
