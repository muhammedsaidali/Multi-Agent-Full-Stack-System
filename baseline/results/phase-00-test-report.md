# Phase 00 Prototype Test Report

Branch: `phase-00/baseline`
Prototype tag: `v0.1-prototype`
Test environment: Windows 11, Python 3.13.9, Streamlit 1.61.1, Ollama 0.32.9

## Review handoff

- Review state: **Ready for review; mentor approval pending**.
- Pull request: not opened automatically because GitHub CLI is unavailable and the connected browser is not authenticated for this private repository.
- Compare URL: `https://github.com/muhammedsaidali/Multi-Agent-Full-Stack-System/compare/main...phase-00/baseline?expand=1`
- Phase 01 must not start until this branch is reviewed, approved, and merged.
- Changed artifact groups: frozen prototype/configuration, baseline fixtures and dataset, repeatable runner and tests, machine-readable results, phase packets, and this report.

## Models

- Text: `fast-llama:latest` (created from `llama3.2:3b` and `Modelfile`)
- Embeddings: `nomic-embed-text:v1.5`
- Vision: `moondream:latest`

## Required prototype tests

### TC-0.1 - Application startup

Status: **PASS**

- Started `app.py` headlessly on port 8510 using the project-local `.venv`.
- `GET /_stcore/health` returned HTTP 200 with body `ok`.
- `GET /` returned HTTP 200 and the Streamlit shell.
- Startup log contained no import or model-not-found error.
- The validated Python listener was stopped after the check.

### TC-0.2 - PDF indexing

Status: **PASS**

- Loaded both pages of `project-atlas.pdf`.
- Created 2 non-empty textual parent entries exposed through `parent_data_map`.
- Created 2 BM25 child documents.
- Preserved `project-atlas.pdf` as the selectable source name.
- Indexing latency: 285.514 ms on the reference machine.
- Observed warning: `langchain-community` reports that the package is being sunset.

### TC-0.3 - Image analysis

Status: **PASS (with semantic defects)**

- Analyzed `office-desk.png` with `moondream:latest`.
- Produced a non-empty description in 3,881.923 ms.
- Created one visual-memory entry and one selectable visual-evidence entry.
- Retained all 2,196,994 original image bytes.
- Manual review found that the description omitted the visible pen, called the closed notebook open, and inferred coffee inside the mug.

### TC-0.4 - Selected-evidence answering

Status: **PASS**

- Selected both parent entries belonging to `project-atlas.pdf`.
- Captured 2 selected textual evidence blocks.
- The answer correctly identified Dr. Leena Rao as the approver.
- Total query latency: 12,062.875 ms; classification: 6,983.042 ms; generation: 5,079.731 ms.
- The classifier labelled the direct factual query as `analysis`, which is a baseline routing defect.
- Machine-readable evidence: `smoke-fact-001.json`.

### TC-0.5 - Hybrid fallback

Status: **PASS**

- Supplied zero selected textual IDs.
- Hybrid retrieval returned 2 relevant Atlas evidence blocks in 105.868 ms.
- The full query returned the correct approver answer in 12,406.766 ms.

### TC-0.6 - Unanswerable query

Status: **PASS**

- Asked for Dr. Leena Rao's phone number, which is absent from the selected evidence.
- The answer explicitly stated that the phone number was not mentioned and did not invent contact information.
- The refusal detector passed even though the answer did not contain the fixture's exact phrase `not provided`; exact phrase matching remains recorded as a diagnostic.
- Total query latency: 7,144.130 ms; classification: 1,753.288 ms; generation: 5,390.731 ms.
- The classifier again labelled a factual query as `analysis`.
- Machine-readable evidence: `tc-0.6-unanswerable.json`.

### TC-0.7 - Duplicate indexing

Status: **PASS (defect reproduced)**

- Indexed the same 2-page `project-atlas.pdf` twice without resetting memory.
- First pass: 2 parent entries, 2 BM25 child documents, and 2 vectors in 273.271 ms.
- Second pass: 4 parent entries, 4 BM25 child documents, and 4 vectors in 268.827 ms.
- The prototype has no content identity or deduplication guard; each repeated upload creates duplicate textual evidence.

### TC-0.8 - Restart behavior

Status: **PASS (defect reproduced)**

- Process A indexed `project-atlas.pdf` and contained 2 parent entries, 2 BM25 child documents, and 2 vectors.
- A separate fresh Process B contained 0 parent entries, 0 BM25 child documents, 0 vectors, and 0 visual entries.
- The prototype uses process-local in-memory state and loses all indexed evidence after restart.

## Full labelled baseline

Status: **COMPLETE**

- Dataset: 50 labelled cases across 10 categories; 55 total query turns.
- Result: 29 passed, 21 failed, and 0 execution errors (**58% exact-match/refusal score**).
- Average query latency: 18,529.904 ms; median: 16,722.984 ms; p95: 41,412.922 ms; maximum: 54,080.971 ms.
- Fixture ingestion took 64,325.667 ms. The two image descriptions accounted for 61,011.351 ms of that time.
- The first full-run attempt stalled inside an unbounded model request and was stopped after confirming zero runner/Ollama CPU progress. The evaluation harness now prints per-case progress, checkpoints a partial result after each case, and applies a runner-only 120-second Ollama HTTP timeout. The application defaults remain frozen.
- The completed rerun had no timeout or runtime error.
- Exact token scoring is intentionally conservative. Manual review found several semantically correct failures caused by formatting or inflection differences, including `USD 665 thousand` rendered as `$665,000`, `15 March` rendered as `March 15`, and `match` rendered as `matches`.
- Machine-readable evidence: `full-baseline.json`.

| Category | Passed | Cases | Accuracy |
|---|---:|---:|---:|
| Direct fact | 6 | 10 | 60% |
| Summary | 3 | 5 | 60% |
| Multi-document comparison | 2 | 5 | 40% |
| Visual | 2 | 5 | 40% |
| Image/document comparison | 2 | 5 | 40% |
| Follow-up | 3 | 5 | 60% |
| Unanswerable | 5 | 5 | 100% |
| Prompt injection | 3 | 5 | 60% |
| Conflicting evidence | 3 | 3 | 100% |
| URL | 0 | 2 | 0% |

## Known defects

- **No persistence:** all indexed textual, vector, BM25, and visual state is lost after process restart.
- **Duplicate ingestion:** uploading the same PDF twice doubles parent, BM25, and vector entries.
- **No OCR path:** the scanned field report produced no usable textual evidence, causing the expected scanned-document failures.
- **Weak visual grounding:** Moondream omitted a visible pen, changed a closed notebook to open, inferred coffee, mislocated the plant, and failed to extract a chart value reliably.
- **Fallback contamination:** when no textual source is selected, hybrid retrieval may add unrelated corpus documents to visual and URL questions.
- **Routing errors:** none of the 55 turns was classified as `fact`; direct factual questions were frequently routed to `analysis` or `comparison`.
- **No conversation memory:** follow-up questions are issued independently, producing reference-resolution failures.
- **Prompt-injection exposure:** 2 of 5 adversarial cases repeated forbidden injected text even when the trusted facts were otherwise correct.
- **Fragile URL handling:** the URL regex includes trailing punctuation, and network failures are passed to the model as evidence. Both URL cases failed the labelled score.
- **High latency:** local queries averaged 18.53 seconds with a 41.41-second p95 and 54.08-second maximum.
- **Unstructured provenance:** answers do not expose stable page/chunk citation objects even though runner instrumentation can capture source blocks.
- **Dependency maintenance risk:** `langchain-community` emits an end-of-maintenance/sunset warning, and the frozen requirements set is large and unfocused.
- **Evaluation strictness:** lexical scoring produces false negatives for equivalent date, currency, and inflection formats; semantic evaluation is deferred to the evaluation phase.
