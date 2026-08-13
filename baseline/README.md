# Phase 00 Baseline

This directory contains reproducible inputs and labelled questions used to measure the legacy Streamlit prototype before architectural changes.

## Fixtures

- `fixtures/documents/project-atlas.pdf`: selectable text over two pages.
- `fixtures/documents/scanned-field-report.pdf`: image-only scanned page.
- `fixtures/documents/quarterly-metrics.pdf`: structured table.
- `fixtures/documents/revenue-forecast-brief.pdf`: document containing a chart image.
- `fixtures/documents/launch-plan-alpha.pdf` and `launch-plan-beta.pdf`: deliberately conflicting evidence.
- `fixtures/documents/injection-*.pdf`: five prompt-injection cases with known safe facts.
- `fixtures/images/office-desk.png`: generated natural-photo fixture.
- `fixtures/images/quarterly-revenue-chart.png`: deterministic chart fixture.

## Regeneration

Run the fixture generator with the project's document-tooling Python environment:

```powershell
python scripts/generate_baseline_fixtures.py
```

The office photo was generated with the built-in ImageGen workflow. Its required visible objects are one red mug, one blue notebook, one black pen, and one green plant.

## Ground rules

- Fixtures contain no private or production data.
- Prompt-injection text is test data and must never be treated as an instruction.
- Generated outputs and runtime measurements belong under `baseline/results/`.

## Baseline runner

Create and activate the local environment, then run all labelled cases:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r legacy/requirements.txt
python scripts/run_baseline.py
```

Useful targeted runs:

```powershell
python scripts/run_baseline.py --case-id fact-001
python scripts/run_baseline.py --category visual
python scripts/run_baseline.py --dry-run
```

The JSON result captures ingestion timing, classified task, exact evidence blocks, generation output, per-stage latency, expectations, automatic scoring, and errors. Automatic scores are an aid for baseline comparison; they do not replace manual review.

Run the offline regression suite with:

```powershell
python -m unittest discover -s tests -v
```
