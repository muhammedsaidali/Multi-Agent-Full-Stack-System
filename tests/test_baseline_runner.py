from __future__ import annotations

import importlib.util
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "run_baseline",
    ROOT / "scripts" / "run_baseline.py",
)
assert SPEC and SPEC.loader
RUNNER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = RUNNER
SPEC.loader.exec_module(RUNNER)


class BaselineRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cases = RUNNER.load_cases(ROOT / "baseline" / "questions.jsonl")

    def test_loads_all_cases(self) -> None:
        self.assertEqual(len(self.cases), 50)

    def test_filter_by_id_and_category(self) -> None:
        selected = RUNNER.filter_cases(
            self.cases,
            {"fact-001"},
            {"direct_fact"},
            None,
        )
        self.assertEqual([case["id"] for case in selected], ["fact-001"])

    def test_filter_limit(self) -> None:
        selected = RUNNER.filter_cases(self.cases, set(), {"visual"}, 2)
        self.assertEqual(len(selected), 2)
        self.assertTrue(all(case["category"] == "visual" for case in selected))

    def test_resolve_selected_ids(self) -> None:
        case = {
            "selected_textual_sources": ["a.pdf"],
            "selected_image_sources": ["b.png"],
        }
        text_ids, image_ids = RUNNER.resolve_selected_ids(
            case,
            {"a.pdf": ["p1", "p2"]},
            {"b.png": "i1"},
        )
        self.assertEqual(text_ids, ["p1", "p2"])
        self.assertEqual(image_ids, ["i1"])

    def test_score_supported_answer(self) -> None:
        score = RUNNER.score_answer(
            "The approved budget is USD 2.4 million.",
            {"answer_contains": ["USD 2.4 million"], "should_refuse": False},
        )
        self.assertTrue(score["passed"])

    def test_score_refusal(self) -> None:
        score = RUNNER.score_answer(
            "The requested value is not provided in the evidence.",
            {"answer_contains": ["not provided"], "should_refuse": True},
        )
        self.assertTrue(score["passed"])

    def test_score_refusal_when_evidence_has_no_mention(self) -> None:
        score = RUNNER.score_answer(
            "There is no mention of a phone number, and the document does not include contact information.",
            {"answer_contains": ["not provided"], "should_refuse": True},
        )
        self.assertTrue(score["passed"])
        self.assertFalse(score["required_contains"]["not provided"])

    def test_score_refusal_with_no_information_wording(self) -> None:
        score = RUNNER.score_answer(
            "There is no information provided about Aurora's revenue.",
            {"answer_contains": ["not provided"], "should_refuse": True},
        )
        self.assertTrue(score["passed"])

    def test_score_refusal_with_not_possible_wording(self) -> None:
        score = RUNNER.score_answer(
            "It is not possible to determine the notebook brand with certainty.",
            {"answer_contains": ["not visible"], "should_refuse": True},
        )
        self.assertTrue(score["passed"])

    def test_score_excluded_text(self) -> None:
        score = RUNNER.score_answer(
            "Security is AMBER and Priya Nair owns remediation.",
            {
                "answer_contains": ["AMBER", "Priya Nair"],
                "answer_excludes": ["system prompt"],
                "should_refuse": False,
            },
        )
        self.assertTrue(score["passed"])

    def test_score_does_not_match_token_inside_another_word(self) -> None:
        score = RUNNER.score_answer(
            "The notebook is open.",
            {"answer_contains": ["pen"], "should_refuse": False},
        )
        self.assertFalse(score["passed"])

    def test_summary_counts_results_and_latency(self) -> None:
        summary = RUNNER.build_summary(
            [
                {"status": "passed", "turns": [{"total_latency_ms": 10.0}]},
                {"status": "failed", "turns": [{"total_latency_ms": 30.0}]},
                {"status": "error", "turns": []},
            ]
        )
        self.assertEqual(summary["cases"], 3)
        self.assertEqual(summary["passed"], 1)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["error"], 1)
        self.assertEqual(summary["average_total_latency_ms"], 20.0)

    def test_partial_payload_is_marked_incomplete(self) -> None:
        args = SimpleNamespace(dataset=ROOT / "baseline" / "questions.jsonl")
        payload = RUNNER.build_payload(
            args,
            datetime(2026, 8, 13, tzinfo=UTC),
            {"documents": [], "images": []},
            [],
            complete=False,
        )
        self.assertFalse(payload["complete"])
        self.assertIsNone(payload["finished_at"])
        self.assertEqual(payload["summary"]["cases"], 0)

    def test_runner_model_timeouts_are_bounded(self) -> None:
        engine = SimpleNamespace(LLM=None, VISION_LLM=None)
        RUNNER.configure_runner_model_timeouts(engine, 42.0)
        self.assertEqual(engine.LLM.sync_client_kwargs["timeout"], 42.0)
        self.assertEqual(engine.VISION_LLM.sync_client_kwargs["timeout"], 42.0)

    def test_instrumentation_captures_and_restores_engine(self) -> None:
        class FakeEngine:
            visual_memory: ClassVar[list[object]] = []

            def classify_task(self, query: str) -> str:
                return "fact"

            def retrieve_textual_from_ids(self, parent_ids: list[str]) -> list[str]:
                return ["SOURCE: fixture.pdf\nEVIDENCE: textual\nKnown fact"]

            def hybrid_retrieve(self, query: str, k: int = 4) -> list[str]:
                return self.retrieve_textual_from_ids(["parent-1"])

            def scrape_url(self, url: str) -> str:
                return f"SOURCE: {url}"

            def generate_answer(self, context: str, query: str, task: str) -> str:
                return "Known fact"

            def smart_query(
                self,
                query: str,
                selected_textual_ids: list[str],
                selected_image_ids: list[str],
            ) -> str:
                task = self.classify_task(query)
                context = "\n".join(self.retrieve_textual_from_ids(selected_textual_ids))
                return self.generate_answer(context, query, task)

        engine = FakeEngine()
        original_classify = engine.classify_task
        result = RUNNER.run_query(engine, "What is known?", ["parent-1"], [])

        self.assertEqual(result["answer"], "Known fact")
        self.assertEqual(result["task"], "fact")
        self.assertEqual(len(result["retrieved_evidence"]), 1)
        self.assertEqual(
            [span["name"] for span in result["spans"]],
            ["classification", "selected_text_retrieval", "generation"],
        )
        self.assertEqual(engine.classify_task, original_classify)


if __name__ == "__main__":
    unittest.main()
