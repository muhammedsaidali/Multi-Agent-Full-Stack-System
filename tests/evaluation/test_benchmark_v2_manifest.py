"""Keep public benchmark provenance and seed labels internally consistent."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "evaluations/datasets/benchmark-v2"


def test_sources_have_stable_provenance_and_integrity() -> None:
    manifest = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
    sources = manifest["sources"]
    assert len(sources) == len({source["source_id"] for source in sources})
    for source in sources:
        assert source["url"].startswith("https://")
        assert source["filename"].endswith(".pdf")
        assert len(source["sha256"]) == 64
        assert source["size_bytes"] > 0
        assert source["pdf_pages"] > 0


def test_all_seed_cases_refer_to_existing_source_pages() -> None:
    sources = {
        source["source_id"]: source
        for source in json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))["sources"]
    }
    cases = [
        json.loads(line)
        for filename in ("source_cases.jsonl", "visual_cases.jsonl")
        for line in (ROOT / filename).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(cases) == len({case["query_id"] for case in cases})
    for case in cases:
        assert case["selected_source_ids"]
        assert case["source_pages"]
        assert case["review_status"] == "source_checked_one_reviewer"
        for locator in case["source_pages"]:
            source = sources[locator["source_id"]]
            assert locator["source_id"] in case["selected_source_ids"]
            assert 1 <= locator["pdf_page"] <= source["pdf_pages"]
