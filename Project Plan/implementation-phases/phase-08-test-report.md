# Phase 08 Test Report

Date: 2026-08-24

Status: `Ready for review`

Branch: `phase-08/hybrid-retrieval`

Pull request: [#9](https://github.com/muhammedsaidali/Multi-Agent-Full-Stack-System/pull/9)

Acceptance commit: `88cb649`

Hosted validation: [GitHub Actions run 32694767410](https://github.com/muhammedsaidali/Multi-Agent-Full-Stack-System/actions/runs/32694767410)

## Implementation summary

- Added typed retrieval contracts for complete evidence payloads, dense and sparse candidates, scoped requests, fused rankings, refusal decisions, and diagnostics.
- Added a Qdrant adapter with named text-dense, image-dense, and sparse vectors plus server-side user, workspace, document, version, modality, selected-document, and deletion filters.
- Added a configurable ingestion-stage indexer that projects durable relational child chunks and visual assets into Qdrant, calculates active workspace authorization, and atomically rebuilds a document version without stale points.
- Added deterministic hashed sparse term-frequency encoding, Reciprocal Rank Fusion, stable tie-breaking, parent deduplication, text/visual separation, bounded candidate pools, and token-budget selection.
- Added a safe reranker with typed structured scores, deterministic fallback, relevance thresholds, and explicit low-confidence refusal.
- Added retrieval-event persistence for query hashes, scope, candidate counts, timings, model versions, selected evidence, and refusal diagnostics without storing raw queries.
- Added a labelled 12-query benchmark and executable quality gate comparing dense, sparse, fused, and reranked hybrid retrieval.
- Added live Qdrant `v1.18.2` acceptance to the shared hosted PostgreSQL, MinIO, Redis, OCR, and worker-recovery job.

## Mandatory test results

| Test | Result | Evidence |
|---|---|---|
| TC-8.1 RRF math | Pass | Unit tests verify the exact reciprocal-rank formula and per-channel contribution accounting. |
| TC-8.2 parent deduplication | Pass | Fusion retains the strongest child per parent with deterministic ordering and traceable channel scores. |
| TC-8.3 tenant filter | Pass | Unit and live Qdrant tests exclude foreign users and workspaces through server-side payload filters. |
| TC-8.4 selected documents | Pass | Document and immutable-version selection filters exclude otherwise similar evidence. |
| TC-8.5 modality | Pass | Text and visual searches use distinct modality filters and named dense-vector spaces. |
| TC-8.6 stable ordering | Pass | Equal-score candidates use stable identifiers as deterministic tie-breakers. |
| TC-8.7 exact keyword | Pass | Sparse retrieval and the labelled benchmark recover the exact account-lock identifier. |
| TC-8.8 paraphrase | Pass | Dense candidates recover semantic paraphrases represented in the benchmark. |
| TC-8.9 hybrid advantage | Pass | Hybrid MRR/NDCG are `1.0`, above dense MRR/NDCG `0.5833` and sparse MRR/NDCG `0.5`. |
| TC-8.10 reranker improvement | Pass | Reranking raises fused NDCG@5 from `0.7014` to hybrid NDCG@5 `1.0`. |
| TC-8.11 deletion | Pass | Deleted payloads are hidden by default; live Qdrant version deletion removes both text and visual evidence. |
| TC-8.12 irrelevant-evidence refusal | Pass | Low scores return an explicit empty `LOW_CONFIDENCE` result; benchmark refusal accuracy is `1.0`. |

## Quality-gate results

The deterministic labelled benchmark passed with no failures:

| Channel | Hit Rate@5 | Recall@5 | MRR | NDCG@5 |
|---|---:|---:|---:|---:|
| Dense | 0.5833 | 0.5833 | 0.5833 | 0.5833 |
| Sparse | 0.5000 | 0.5000 | 0.5000 | 0.5000 |
| Fused before reranking | 1.0000 | 1.0000 | 0.5972 | 0.7014 |
| Hybrid after reranking | 1.0000 | 1.0000 | 1.0000 | 1.0000 |

Required hybrid thresholds were Hit Rate@5 `>= 0.85`, Recall@5 `>= 0.75`, MRR `>= 0.70`, and NDCG@5 `>= 0.75`. Hybrid retrieval passed every threshold and measurably outperformed both single-channel baselines.

## Validation evidence

Local validation at acceptance commit `88cb649`:

- Ruff lint and formatting: pass across 192 files.
- MyPy strict mode: no issues in 85 source files.
- Pytest: 325 passed and seven opt-in live tests/modules skipped by default.
- Coverage: 84% repository total; the retrieval-indexing worker stage has 100% line coverage.
- GitHub Actions structure and immutable action pins: pass.
- Phase 08 evaluation runner: pass with refusal accuracy `1.0` and no quality-gate failures.

Hosted pull-request validation:

- All four required checks passed on pull request #9.
- Python validation passed on Python 3.11 and 3.13; frontend validation passed.
- The acceptance job provisioned PostgreSQL, Redis, pinned MinIO, Tesseract, and pinned Qdrant `v1.18.2`.
- Live PostgreSQL, object-storage, ingestion-recovery, document-processing, multimodal-processing, scoped hybrid-retrieval, refusal, and Qdrant version-cleanup tests passed.

## Commit checkpoints

- `6c4128d` - start Phase 08 hybrid retrieval
- `834e6b7` - define hybrid retrieval boundary
- `7dd3919` - add tenant-filtered Qdrant retrieval
- `8a07828` - add deterministic retrieval fusion
- `60351f6` - add safe retrieval reranking
- `afe34e3` - orchestrate measured hybrid retrieval
- `796212a` - persist hybrid retrieval diagnostics
- `3b2f8df` - add Phase 08 retrieval quality gate
- `9507a88` - add live Qdrant retrieval acceptance
- `88cb649` - index durable evidence into Qdrant

## Security, durability, and isolation review

- Every search filter is applied inside Qdrant and requires an active user ID plus workspace ID; optional document/version restrictions further narrow the scope.
- Active workspace membership is materialized into each evidence payload during an idempotent document-version rebuild.
- Original query text is not persisted in retrieval diagnostics; only a hash and bounded operational metadata are stored.
- Deleted evidence is excluded by default, and explicit version cleanup removes all text and visual points using workspace-owned selectors.
- Vector names and dimensions are validated; malformed vectors are permanent ingestion failures, while temporary Qdrant outages remain retryable.
- Reranker failure cannot fabricate relevance: the service falls back to deterministic fused scores and still applies the relevance threshold.

## Files and components changed

- `packages/retrieval/`: contracts, dense/sparse encoding, fusion, reranking, selection, orchestration, grading, and relational evidence indexing.
- `packages/storage/qdrant.py`: named-vector collection management, scoped searches, upserts, and version deletion.
- `packages/storage/repositories/retrieval_events.py`: diagnostic persistence boundary.
- `packages/ingestion/retrieval_stages.py` and `apps/worker/runtime.py`: configurable durable indexing-stage integration.
- `evaluations/retrieval/`: versioned dataset schema, metrics, runner, and reference fixture.
- `tests/unit/`, `tests/integration/`, and `tests/evaluation/`: Phase 08 unit, live service, isolation, refusal, rebuild, and quality-gate coverage.
- `.github/workflows/ci.yml`: pinned live Qdrant service lifecycle and acceptance execution.

## Known limitations and deferred work

- Docker is unavailable on this workstation, so the live Qdrant service test is enforced by the hosted pull-request job.
- `RETRIEVAL_INDEXING_ENABLED` defaults to `false`; deployed workers must enable it and provide compatible Qdrant and Ollama vector dimensions.
- The versioned 12-query benchmark is intentionally small and deterministic. Broader provider, corpus, latency, drift, and statistical evaluations belong to Phase 15.
- Membership or deletion changes after indexing require a version rebuild or explicit Qdrant cleanup; the Phase 12 API must invoke those lifecycle boundaries for future mutation endpoints.
- Grounded answer synthesis and citation validation are deliberately deferred to Phase 09.

## Review outcome

Pull request #9 is mergeable and all required hosted checks pass. Phase 08 satisfies its tenant isolation, hybrid advantage, reranking, refusal, diagnostic, and durable indexing exit gates and is ready for mentor review. It must be approved and merged before Phase 09 begins.
