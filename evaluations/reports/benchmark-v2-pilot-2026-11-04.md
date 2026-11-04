# Benchmark v2 public-document pilot — 2026-11-04

**Status: exploratory pilot, not a held-out or résumé-ready benchmark.** Five
single-reviewer seed cases were run against two publicly sourced NIST PDFs.
No held-out answer-quality, citation-faithfulness, end-to-end visual-RAG, or
60-case benchmark score has been measured.

After this text pilot, a public-domain USGS water-cycle poster was selected
and two diagram-specific seed questions were source-checked. Its PDF hash is
`72175b737ea706540d88d51c4f94f4c707f4cc5890eba1c398bbef72da2b49f5`;
it is **not included** in the five-question retrieval scores below.

## Source and environment

| Source | SHA-256 | PDF pages | Ingestion |
| --- | --- | ---: | --- |
| NIST AI RMF 100-1 | `7576edb531d9848825814ee88e28b1795d3a84b435b4b797d3670eafdc4a89f1` | 48 | Completed, 1 attempt, 106.3 s |
| NIST AI RMF 600-1 | `6e73620ab6b64e90ef2c04bf0e0d6246185a2f4b1b13cab0df494496cff89b6a` | 64 | Completed, 1 attempt, 156.1 s |
| USGS Water Cycle poster | `72175b737ea706540d88d51c4f94f4c707f4cc5890eba1c398bbef72da2b49f5` | 1 | Completed, 1 attempt, 162.4 s |

Sources and canonical URLs: `evaluations/datasets/benchmark-v2/sources.json`.
The NIST isolated workspace was `58b4deaa-ae20-47a0-bb22-c676a2a4cf14`;
the USGS isolated workspace was `3446b6e1-9b70-4a69-92d1-ca0c05b7b732`.
The NIST documents were indexed by the normal pipeline with multimodal processing
disabled for this **text-only** pilot; the normal worker was restored afterward.
Query embeddings used locally available `nomic-embed-text:v1.5` through Ollama.
Sparse indexing used hashed term frequency and RRF, not BM25.

## Live page-level retrieval results

The target is an exact `(document_id, physical_pdf_page)` pair. Recall@5 is
the fraction of labeled page targets appearing among the top five candidates;
MRR@5 uses the rank of the first labeled target. All five cases had at least
one indexed text point on every labeled target page. The per-question rerun,
corpus/dataset hashes, model identifier, configuration, and timings are in
`evaluations/reports/benchmark-v2-text-retrieval-raw-2026-11-04.json`.
Its first dense call includes a 6.1-second cold-start effect; do not treat
these five timings as production p50/p95 latency.

| Query | Dense recall@5 | Sparse recall@5 | Fused recall@5 | Dense MRR@5 | Fused MRR@5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| b2-001 | 1 | 0 | 1 | 0.333 | 0.200 |
| b2-002 | 1 | 1 | 1 | 1.000 | 0.500 |
| b2-003 | 0 | 0 | 0 | 0 | 0 |
| b2-004 | 1 | 1 | 1 | 0.500 | 1.000 |
| b2-005 | 0 | 0 | 0 | 0 | 0 |
| **Mean, n=5** | **0.600** | **0.400** | **0.600** | **0.367** | **0.340** |

These results show **no fusion improvement** over dense retrieval on this tiny
set. Two fully indexed gold pages were missed in top five. The page labels
still need a second review for alternative acceptable pages and exact answer
support before any final score is reported.

With the newly configured Groq key, a separate run reranked the **top five**
fused candidates for all five labeled questions without a model-call failure.
Its machine-readable result is
`evaluations/reports/benchmark-v2-text-retrieval-groq-2026-11-04.json`.
Mean reranked Recall@5 was **0.600**, unchanged from fusion, while MRR@5 was
**0.600** versus **0.340** for fusion and **0.367** for dense retrieval.
The gold pages for `b2-003` and `b2-005` never entered the reranked top-five
pool, so reranking could not recover them. This is a five-question,
single-reviewer exploratory result, not a held-out improvement claim.

## Expanded direct-text labels (13-case retrieval check)

Eight additional direct-answer labels were checked against physical pages of
the ingested NIST Generative AI Profile, giving **12 direct-text and one
cross-document question**. The original five cases were frozen in
`source_cases_pilot_5.jsonl` so their historical artifacts retain the correct
dataset hash. The expanded labels and raw results are in `source_cases.jsonl`
and `benchmark-v2-text-retrieval-13case-2026-11-04.json`. All 14 labeled page
targets across the 13 cases had at least one indexed text point.

| Method | Mean Recall@5 | Mean MRR@5 | Questions |
| --- | ---: | ---: | ---: |
| Dense | 0.6154 | 0.4872 | 13 |
| Hashed-term-frequency sparse | 0.6154 | 0.5000 | 13 |
| RRF fusion | 0.6923 | 0.5346 | 13 |

Fusion found one additional labeled page in the top five versus dense alone.
This remains a small, single-reviewer, direct-text-heavy pilot. Groq reranking
was **not run on these 13 cases** after the provider began rate-limiting the
full-graph answer pilot; the five-case reranking result above must not be
compared as if it used the expanded question set.
The repository also contains 50 older synthetic labels in
`baseline/questions.jsonl`. They are useful for OCR, visual, conflict,
refusal, and injection regression checks, but have not yet been run through
this new isolated pipeline and are not an independent held-out benchmark.

## Visual pilot (not end-to-end QA)

The normal multimodal worker processed the USGS poster into one `READY` visual
asset, 39 text chunks, and 7,175 OCR characters. The OCR contained the
`groundwater recharge` and `reservoirs` labels but not the phrase
`groundwater discharge`. The stored vision description was only `The water
cycle`; its structured labels list was empty. Thus a completed ingestion job
did not demonstrate that spatial/directional evidence was captured.

The separately rendered 1,600 × 1,095 poster preview (SHA-256
`2733f5efa871515c849bf1dc517b88bd6015773a77eadacc2935862e6e02f6cf`)
was passed directly to local `moondream:latest` with each of the two
source-checked diagram questions. Both calls returned an empty answer
(`done_reason=stop`, one generated token); removing a redundant `Question:`
prefix from the probe prompt did not change that outcome,
so **0/2 direct visual questions received a usable answer**. This is a model
probe, not a production RAG/citation score. The labels still need independent
review, and a second model or image-cropping experiment is needed to diagnose
whether scale, prompting, or model capability caused the blank outputs.

## Synthetic OCR and photograph check (not a representative visual benchmark)

Two existing Phase 00 fixtures were uploaded through the normal API into the
isolated workspace `06201a0d-a994-4247-98bb-645f23cf0896`. The one-page
scanned field report completed in 50.6 seconds with one attempt. Its page was
stored as `OCR`, with 285 normalized characters; all seven visually checked
key fields (date, site, inspected count, damaged count, supervisor, result,
and action) appeared in the OCR text. The page had text and visual Qdrant
points. This is **one easy synthetic page**, not a measured OCR character
error rate across scanned PDFs.

The office photo initially completed in 25.5 seconds and stored 64-dimensional
image and 768-dimensional text embeddings, but its structured Moondream
description was empty. Consequently the indexer skipped it and the workspace
contained no point for that photo. On three visually checked direct questions,
both Ollama's generate and the application's chat endpoint returned `urn`,
`urn`, and an empty answer: **0/3 usable direct visual answers**. Raw endpoint
responses are in the two `benchmark-v2-baseline-photo-*-probe-2026-11-04.json`
artifacts. A simple free-form `Describe this image.` prompt did produce a
caption naming the visible red mug, blue notebook, and green plant.

A narrow photograph-only fallback now tries that free-form description when
the structured description is empty, records its provenance, and marks it
`LOW_CONFIDENCE`; an empty fallback is `UNREADABLE`, not falsely `READY`.
After worker rebuild, the same fixture uploaded to a fresh isolated workspace
(`100a13a6-3e6e-4f67-bc62-5a3d41ae1eed`) completed in 71.8 seconds with
one attempt. Its saved low-confidence caption named the visible objects and
Qdrant contained one `visual` point for the photo. This establishes searchable
visual *caption* evidence, **not** correct end-to-end visual question answering
or citation faithfulness.
After the fallback change, the complete local unit and evaluation suite passed
**479/479**. The earlier **88%** scoped coverage measurement predates this
change and was not rerun for this visual check.

## Single-case answer pilot (no quality aggregate)

The production agent graph (invoked directly, not through the HTTP/SSE route)
was run on text case `b2-001` in the isolated NIST workspace, with only AI RMF
100-1 selected. The expected answer is `2023`.
The Groq run returned a controlled rate-limit response after 24.285 seconds,
with zero selected evidence and zero cited claims; its raw outcome is in
`evaluations/reports/benchmark-v2-answer-pilot-2026-11-04.json`. This is a
failed answer case, not an abstention-quality success. A second run using the
installed local `qwen2.5:3b` model exceeded the graph's 120-second deadline
before an answer was produced. The runner now records future execution
failures as structured results and closes their run records; the timed-out
benchmark-owned run was also marked failed. Neither attempt provides a valid
answer-correctness or citation-faithfulness aggregate.

A separate local diagnostic reduced the fused candidate limit from 20 to 5
and raised the graph deadline from 120 to 300 seconds. It completed in 75.583
seconds, but both document-research attempts failed with `RerankingError` and
the graph incorrectly said the permitted sources lacked evidence. The graph
now returns a safe **search failed; retry later** message for non-rate-limit
research failures. A full-graph recheck under the same diagnostic settings
returned that corrected message in 51.717 seconds. The before/after raw
results are in `benchmark-v2-answer-pilot-ollama-diagnostic-2026-11-04.json`
and `benchmark-v2-answer-pilot-ollama-recheck-2026-11-04.json`. Neither result
answered the question; the reranker remains a quality/availability bottleneck.

An additional one-question reranker diagnostic on `b2-001` found that local
`qwen2.5:3b` still returned an invalid score when the five fused candidates
were scored individually (84.409 seconds). Local `llama3.2:3b` did score all
five individually and moved the labeled page from fused rank 5 to reranked
rank 1, but took 148.588 seconds. This is one exploratory query, **not** a
reranker-quality aggregate or a viable interactive-chat latency. The slow
per-candidate experiment was not adopted in the application. A fresh Groq
attempt on the same query returned HTTP 401 from the currently configured
credential, so no cloud score was obtained. The benchmark runner now records
the sanitized failure detail and can select one labeled query for diagnosis.

## Five-case full-graph answer pilot with the updated Groq key

The key passed model-availability validation, then the production graph was
run once per labeled NIST question using its normal 20-candidate limit and
120-second deadline. The raw artifacts are the five
`benchmark-v2-answer-pilot-groq-*-2026-11-04.json` files (the first case uses
the `valid-key` suffix). The first two answers matched the expected facts:
`2023` and `2028`. Both carried one claim and one evidence item, but were
marked `partial` because a document-research attempt failed. The remaining
three answerable questions returned controlled no-answer messages: two
explicitly cited cloud rate limiting and one reported search failure.

| Query | Expected | Observed outcome | Duration |
| --- | --- | --- | ---: |
| b2-001 | 2023 | Correct factual answer, partial run | 57.346 s |
| b2-002 | No later than 2028 | Correct factual answer, partial run | 64.102 s |
| b2-003 | Four core functions | No answer; cloud rate limit | 79.120 s |
| b2-004 | AI RMF 1.0 | No answer; cloud rate limit | 31.752 s |
| b2-005 | 2023 before 2024 | No answer; search failed | 75.997 s |

Thus **2/5 produced the expected factual answer** under this specific run,
but this is an availability-affected pilot, **not an answer-accuracy estimate**.
The result artifacts count claims and evidence; they do not contain enough
source-passage detail to score citation precision or faithfulness. No
abstention-correctness score is possible because all five questions were
answerable. Mean end-to-end duration was 61.663 seconds for these five runs;
this is not a concurrent-user or production latency benchmark.
The already-running API container initially retained the previous rejected
key; it was recreated after this pilot and then reported the updated Groq
model reachable and available. The web, worker, and backing services remained
running. Provider rate limits may still affect subsequent chat requests.

## Incomplete stages and next work

- Full 20-candidate local-Qwen reranking did not complete promptly. A bounded
  5-candidate attempt ranked the first target first in 33.0 seconds, then the
  second question timed out at 45 seconds. A later 180-second-timeout attempt
  returned an incomplete score set on the first question and was correctly
  rejected by the reranker contract. There is no complete reranker metric.
- The initial Groq credential returned HTTP 401. After the user updated it,
  a synthetic connectivity check succeeded. Full 20-candidate cloud reranking
  then completed for only 3 of 5 cases (the completed cases placed a labeled
  page first). One case returned an incomplete structured score set and one
  hit a model rate limit. These failures are retained in the denominator;
  there is **no valid aggregate cloud-reranking score**.
- Moondream was initially absent, then installed locally. The visual pilot
  above exposes a substantive limitation rather than a successful quality
  result.
- The complete `tests/unit` and `tests/evaluation` suite passed: **476/476**
  on local Python 3.13.9. The latest run measured `packages` and `apps` at
  **88%** scoped coverage (6,836 statements, 594 missed; 1,282 branch
  opportunities, 323 partial branches). This is not a full live-integration or browser-test coverage
  claim. The first restricted-network run stalled at an API test;
  rerunning with local-service access passed. Pytest's cache provider was
  disabled for the successful coverage run because its cache directory was
  not writable.
- Five additional live PostgreSQL acceptance tests passed against a newly
  created, dedicated `multi_agent_benchmark_test` database: two persistence
  cases, one concurrent two-tenant API isolation case (with a deterministic
  fake executor), one memory restart/scope/deletion case, and one LangGraph
  checkpoint restart case. Each test module migrated and rolled back only the
  dedicated `_test` database. This is a functional isolation check, **not** a load-test
  latency or throughput result. The production application database was not
  used for these destructive migration fixtures.
- Two live Celery/Redis recovery tests passed on the dedicated `_test`
  database and an otherwise empty Redis database 15, with a separately named
  queue. They covered queued-job completion after worker restart, duplicate
  delivery idempotence, and cancellation remaining authoritative. Optional
  multimodal processing and retrieval indexing were disabled to isolate queue
  behavior. An earlier run with optional indexing enabled exceeded the test's
  30-second completion wait; that run was not counted as passed. These tests
  used tiny synthetic PDFs and do **not** measure 50-document throughput,
  recovery time under load, or full-pipeline reliability.
- A separate 50-document synthetic core-ingestion run is preserved in
  `evaluations/reports/benchmark-v2-worker-recovery-2026-11-04.json`. It queued
  50 distinct one-page PDFs in 1.775 seconds, forcibly killed the sole worker
  after 8 completions, and restarted it. After a 60-second automatic-recovery
  grace period, 49 had completed and the interrupted `PARSING` job was still
  `RUNNING`. Explicitly republishing that one stale job completed the run:
  **50/50 completed, 0 failed, 1 second attempt, 0 additional attempts from a
  post-completion duplicate delivery**. The full procedure took 81.068 seconds,
  including the deliberate 60-second observation window. This demonstrates
  resumability with intervention, **not automatic in-flight recovery** or
  real-document ingestion throughput. OCR, vision, and Qdrant indexing were
  intentionally disabled. The first run was stopped after the same 49/50
  stall exceeded 100 seconds; its broker state was preserved in Redis DB 15.
- Expand source diversity and labels to 60 reviewed questions; bind acceptable
  evidence IDs, measure reranker and answer quality, and run held-out tests
  before using a benchmark improvement in a résumé.
