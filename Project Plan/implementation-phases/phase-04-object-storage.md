# Phase 04 - Object Storage and Secure Upload

Status: `Ready for review`
Branch: `phase-04/file-storage`  
Depends on: Phase 03 complete

## Outcome

Original files are validated, hashed, and stored independently of the application filesystem.

## Scope

- Add MinIO locally and an object-storage abstraction for upload, download, delete, exists, and signed URL.
- Calculate/store SHA-256; validate extension, MIME, signature, and configured size.
- Generate safe object keys, preserve original names only as metadata, and prevent content-hash duplicates.
- Track pending, uploaded, processing, ready, failed, and deleted states transactionally.

## Required verification

- TC-4.1 PDF; TC-4.2 image; TC-4.3 disguised executable; TC-4.4 oversized file.
- TC-4.5 duplicate content; TC-4.6 same name/different content; TC-4.7 traversal filename.
- TC-4.8 signed URL expiry; TC-4.9 storage failure consistency.

## Exit gate

Uploads are validated, deduplicated, persistent, and safe even when object storage fails.

Acceptance evidence is recorded in [phase-04-test-report.md](phase-04-test-report.md). Pull request #5 completed all four hosted checks and is ready for project-owner review.

## Explicitly deferred

No parsing, OCR, embeddings, worker execution, or retrieval.
