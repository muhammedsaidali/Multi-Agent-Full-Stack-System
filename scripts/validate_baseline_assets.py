"""Validate the Phase 00 fixtures and labelled question dataset."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from PIL import Image
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "baseline"
QUESTIONS = BASELINE / "questions.jsonl"

MINIMUM_COUNTS = {
    "direct_fact": 10,
    "summary": 5,
    "multi_document_comparison": 5,
    "visual": 5,
    "image_document_comparison": 5,
    "follow_up": 5,
    "unanswerable": 5,
    "prompt_injection": 5,
    "conflicting_evidence": 3,
    "url": 2,
}


def load_cases() -> list[dict[str, object]]:
    cases: list[dict[str, object]] = []
    with QUESTIONS.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            try:
                cases.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise AssertionError(f"Invalid JSON on line {line_number}: {exc}") from exc
    return cases


def validate_dataset(cases: list[dict[str, object]]) -> None:
    ids = [str(case["id"]) for case in cases]
    assert len(ids) == len(set(ids)), "Question IDs must be unique"
    assert len(cases) == sum(MINIMUM_COUNTS.values()), (
        "Dataset must contain exactly the required 50 baseline cases"
    )

    counts = Counter(str(case["category"]) for case in cases)
    assert counts == Counter(MINIMUM_COUNTS), f"Unexpected category counts: {counts}"

    required_fields = {
        "id",
        "category",
        "query",
        "sources",
        "selected_textual_sources",
        "selected_image_sources",
        "expected",
    }
    for case in cases:
        missing = required_fields - case.keys()
        assert not missing, f"{case.get('id')} is missing fields: {sorted(missing)}"
        expected = case["expected"]
        assert isinstance(expected, dict), f"{case['id']} expected must be an object"
        assert "answer_contains" in expected and "should_refuse" in expected
        for source in case["sources"]:
            if str(source).startswith("http"):
                continue
            assert (ROOT / str(source)).is_file(), f"Missing source for {case['id']}: {source}"


def validate_documents() -> None:
    documents = sorted((BASELINE / "fixtures" / "documents").glob("*.pdf"))
    assert len(documents) == 11, f"Expected 11 PDFs, found {len(documents)}"
    for document in documents:
        reader = PdfReader(document)
        assert reader.pages, f"No pages in {document.name}"
        assert document.stat().st_size > 1_000, f"Suspiciously small PDF: {document.name}"

    atlas = PdfReader(BASELINE / "fixtures" / "documents" / "project-atlas.pdf")
    assert len(atlas.pages) == 2
    assert "Dr. Leena Rao" in (atlas.pages[0].extract_text() or "")
    assert "30 June 2026" in (atlas.pages[1].extract_text() or "")

    scan = PdfReader(BASELINE / "fixtures" / "documents" / "scanned-field-report.pdf")
    assert not (scan.pages[0].extract_text() or "").strip(), "Scanned fixture must be image-only"

    metrics = PdfReader(BASELINE / "fixtures" / "documents" / "quarterly-metrics.pdf")
    metrics_text = metrics.pages[0].extract_text() or ""
    for token in ("Q1", "Q4", "120", "220", "91"):
        assert token in metrics_text


def validate_images() -> None:
    image_dir = BASELINE / "fixtures" / "images"
    expected_images = {"office-desk.png", "quarterly-revenue-chart.png"}
    actual_images = {path.name for path in image_dir.glob("*.png")}
    assert actual_images == expected_images, f"Unexpected image fixtures: {actual_images}"
    for image_path in image_dir.glob("*.png"):
        with Image.open(image_path) as image:
            image.verify()
        with Image.open(image_path) as image:
            assert image.width >= 1_000 and image.height >= 700


def main() -> None:
    cases = load_cases()
    validate_dataset(cases)
    validate_documents()
    validate_images()
    counts = Counter(str(case["category"]) for case in cases)
    print("PASS: baseline assets are valid")
    print(f"Question cases: {len(cases)}")
    for category in MINIMUM_COUNTS:
        print(f"  {category}: {counts[category]}")
    print("PDF fixtures: 11")
    print("Image fixtures: 2")


if __name__ == "__main__":
    main()
