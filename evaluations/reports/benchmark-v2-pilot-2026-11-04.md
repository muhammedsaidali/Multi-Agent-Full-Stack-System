# Benchmark v2 public-document pilot — 2026-11-04

**Status: exploratory pilot, not a held-out or résumé-ready benchmark.** Five
single-reviewer seed cases were run against two publicly sourced NIST PDFs.
No answer-generation, citation-faithfulness, visual-understanding, or 60-case
benchmark score has been measured.

## Source and environment

| Source | SHA-256 | PDF pages | Ingestion |
| --- | --- | ---: | --- |
| NIST AI RMF 100-1 | `7576edb531d9848825814ee88e28b1795d3a84b435b4b797d3670eafdc4a89f1` | 48 | Completed, 1 attempt, 106.3 s |
| NIST AI RMF 600-1 | `6e73620ab6b64e90ef2c04bf0e0d6246185a2f4b1b13cab0df494496cff89b6a` | 64 | Completed, 1 attempt, 156.1 s |

Sources and canonical URLs: `evaluations/datasets/benchmark-v2/sources.json`.
The isolated workspace was `58b4deaa-ae20-47a0-bb22-c676a2a4cf14`.
Documents were indexed by the normal pipeline with multimodal processing
disabled for this **text-only** pilot; the normal worker was restored afterward.
Query embeddings used locally available `nomic-embed-text:v1.5` through Ollama.
Sparse indexing used hashed term frequency and RRF, not BM25.

## Live page-level retrieval results

The target is an exact `(document_id, physical_pdf_page)` pair. Recall@5 is
the fraction of labeled page targets appearing among the top five candidates;
MRR@5 uses the rank of the first labeled target. All five cases had at least
one indexed text point on every labeled target page.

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

## Incomplete stages and next work

- Full 20-candidate local-Qwen reranking did not complete promptly. A bounded
  5-candidate attempt ranked the first target first in 33.0 seconds, then the
  second question timed out at 45 seconds. A later 180-second-timeout attempt
  returned an incomplete score set on the first question and was correctly
  rejected by the reranker contract. There is no complete reranker metric.
- The configured Groq API returned HTTP 401 for structured reranking. The key
  was neither printed nor changed. This blocks a cloud-backed pilot until a
  valid credential is configured.
- The configured Moondream model was absent from `ollama list`; its partial
  download was stopped. No OCR/visual quality result is implied here.
- 51 targeted ingestion/retrieval/security/evaluation tests passed, 19
  agent-graph tests passed, and 2 pilot-scoring tests passed. A separate local auth API test stalled and was
  interrupted; it is not counted as passed. Pytest also warned that its cache
  directory was not writable.
- Expand source diversity and labels to 60 reviewed questions; bind acceptable
  evidence IDs, measure reranker and answer quality, and run held-out tests
  before using a benchmark improvement in a résumé.
