# Phase 08 - Hybrid Retrieval

Status: `Ready for review`
Branch: `phase-08/hybrid-retrieval`  
Depends on: Phase 07 complete
Pull request: [#9](https://github.com/muhammedsaidali/Multi-Agent-Full-Stack-System/pull/9)

Verification: [Phase 08 test report](phase-08-test-report.md)

## Outcome

Qdrant provides tenant-filtered dense/sparse retrieval, RRF, parent deduplication, reranking, and measurable gains.

## Scope

- Configure dense and sparse representations with complete metadata payloads.
- Enforce user, workspace, document, version, modality, deletion, and selected-document filters in retrieval.
- Retrieve broad candidate pools, apply Reciprocal Rank Fusion, deduplicate by parent, rerank, and select within token budget.
- Return/store diagnostics and separate text/visual retrieval.

## Required verification

- TC-8.1 RRF math; TC-8.2 parent dedup; TC-8.3 tenant filter.
- TC-8.4 selected documents; TC-8.5 modality; TC-8.6 stable ordering.
- TC-8.7 exact keyword; TC-8.8 paraphrase; TC-8.9 hybrid advantage.
- TC-8.10 reranker improvement; TC-8.11 deletion; TC-8.12 irrelevant-evidence refusal.

## Quality gate

- Hit Rate@5 >= 0.85; Recall@5 >= 0.75; MRR >= 0.70; NDCG@5 >= 0.75.
- Hybrid retrieval must measurably outperform dense-only and sparse-only baselines.

## Exit gate

Retrieval is independently tested, diagnosed, and measured before any agent implementation.
