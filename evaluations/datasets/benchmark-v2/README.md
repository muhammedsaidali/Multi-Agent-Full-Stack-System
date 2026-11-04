# Benchmark v2: representative document QA

Status: **three public sources ingested in isolated local pilots; 13 text and
two visual source-checked seed cases; no second-reviewer approval or final
benchmark scores yet**. The
pilot's live retrieval findings and failure categories are in
`evaluations/reports/benchmark-v2-pilot-2026-11-04.md`. Do not report the
Phase 08/09 reference-run scores as benchmark-v2 results.
The separate synthetic 50-document worker-restart artifact is in
`evaluations/reports/benchmark-v2-worker-recovery-2026-11-04.json`.
It required manual republishing of one in-flight job; it is not evidence of
automatic crash recovery for that job or real-document throughput.
The first production-graph answer case is in
`evaluations/reports/benchmark-v2-answer-pilot-2026-11-04.json`; Groq was
rate-limited. A later five-case pilot with an updated key produced two expected
factual answers and three research/provider failures; see the pilot report.
This is not a held-out answer-quality aggregate. A local
Qwen diagnostic exposed a reranker failure that previously produced a false
"missing evidence" message; the before/after artifacts and regression test
record the corrected user-facing failure message, not a correct answer.

`sources.json` identifies two NIST publications and a USGS poster with their PDF URLs.
`source_cases_pilot_5.jsonl` freezes the five labels used by the first pilot
artifacts; `source_cases.jsonl` adds eight source-checked direct-text cases
without rewriting those earlier artifact hashes. The
existing `baseline/questions.jsonl` already contains 50 labeled synthetic
regression questions across text, images, scanned documents, conflicts,
refusals, and injection. Reuse those fixtures for functional coverage rather
than inventing duplicate questions, but do not count them as independently
reviewed or held-out public-document cases; the two URL questions also need
separate treatment from uploaded-file retrieval. The
USGS public-domain water-cycle poster is also listed in `sources.json`, with
two spatial/directional diagram questions in `visual_cases.jsonl`. These visual
cases are excluded from the text-only retrieval pilot. The USGS poster ingested
successfully, but a direct Moondream probe returned empty answers for both
visual questions. This is not an end-to-end visual-RAG score.
`baseline_visual_sources.json` and `baseline_visual_cases.jsonl` add a tiny
synthetic scanned-PDF/photo check. They expose the difference between successful
OCR, an empty structured photo caption, and a searchable low-confidence caption
after the photograph-only fallback. They are development fixtures, not held-out
real-world visual evidence.
The
`pdf_page` field is one-based physical PDF page, not the publication's printed
page number. These are seed cases only, not a held-out evaluation set. NIST's
library says its federal publications are generally public domain in the US;
third-party material and rights outside the US still require review.

## Scope and sampling

Target 60 independently reviewed questions, sampled before running any model:

| Category | Count | Required source |
| --- | ---: | --- |
| Direct text fact and paraphrase | 12 | Searchable PDFs |
| Cross-page or cross-document synthesis | 10 | At least two cited passages |
| OCR-dependent text | 8 | Scanned PDF or screenshot |
| Visual interpretation beyond OCR | 8 | Chart, diagram, or photograph |
| Conflicting or time/version-sensitive evidence | 8 | Two explicitly conflicting sources |
| Unanswerable or out-of-scope | 8 | No supporting selected evidence |
| Tenant/source-scope negative cases | 6 | Evidence exists only outside permitted scope |

The existing `baseline/fixtures` directory contains 11 PDFs and 2 standalone
images. That is a starting pool, **not** proof of a representative 60-question
corpus. Add independently authored documents with known provenance and usage
rights before finalizing labels. Do not commit private user uploads, API keys,
or personal data. Keep test and tuning documents separate; freeze a held-out
set before prompt, retrieval, or threshold changes.

## Labeling contract

For each case record: stable query ID, category, exact question, permitted
workspace/document/version IDs, expected answer or refusal, atomic supported
claims, every acceptable evidence ID and document/page or image locator, and a
short rationale. Record whether the answer requires OCR, visual interpretation,
multiple sources, or conflict handling. Two reviewers should check each label
against the source; disagreements are resolved before running the system.

The existing retrieval and generation JSONL schemas in `evaluations/` can hold
ranked relevance and expected citation/decision labels. A benchmark-v2 runner
must additionally bind those labels to real ingested document/version/evidence
IDs and record the exact source-file hashes, model versions, prompts, settings,
and run timestamp. Do not copy invented `ev-*` IDs from the reference fixtures.

## Paired comparison

Run every case against the same frozen corpus and authorization scope:

1. Dense-only retrieval plus the same answer generator.
2. Dense + hashed-term-frequency sparse retrieval with RRF.
3. The production hybrid pipeline, adding reranking and evidence selection.

This implementation uses hashed term frequency, **not BM25**. Keep model,
generation prompt, token budget, and query set fixed across variants. Report
Recall@5, MRR, nDCG@5, abstention correctness, answer correctness, citation
precision/recall, unsupported-claim rate, and p50/p95 retrieval and end-to-end
latency. Publish numerator/denominator and per-category counts alongside each
aggregate. Track model-call count, tokens, and errors separately; failures are
not silently excluded from latency or quality results.

## Release gate

No résumé percentage or production-quality claim is justified until the
corpus, labels, baseline implementation, and raw run outputs are committed or
otherwise reviewable, the full run is reproducible, and a held-out result is
reported with its sample size and limitations.
