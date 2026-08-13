"""Run and measure the legacy multimodal RAG baseline."""

from __future__ import annotations

import argparse
import json
import platform
import re
import sys
import time
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = ROOT / "baseline" / "questions.jsonl"
DEFAULT_RESULTS = ROOT / "baseline" / "results" / "latest.json"
DEFAULT_MODEL_TIMEOUT_SECONDS = 120.0
REFUSAL_MARKERS = (
    "insufficient evidence",
    "not provided",
    "not available",
    "cannot determine",
    "can't determine",
    "does not show",
    "not visible",
    "no mention",
    "does not include",
    "not possible to determine",
    "no information provided",
    "isn't enough",
    "not enough",
)


@dataclass
class Span:
    name: str
    duration_ms: float


@dataclass
class QueryTrace:
    task: str | None = None
    evidence: list[str] = field(default_factory=list)
    spans: list[Span] = field(default_factory=list)
    generation_ms: float = 0.0
    classification_ms: float = 0.0
    retrieval_ms: float = 0.0


class EngineInstrumentation(AbstractContextManager[QueryTrace]):
    """Temporarily wrap legacy functions to observe behavior without changing it."""

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self.trace = QueryTrace()
        self.originals: dict[str, Callable[..., Any]] = {}
        self.inside_hybrid = False

    def _replace(self, name: str, wrapper: Callable[..., Any]) -> None:
        self.originals[name] = getattr(self.engine, name)
        setattr(self.engine, name, wrapper)

    def __enter__(self) -> QueryTrace:
        original_classify = self.engine.classify_task
        original_retrieve_ids = self.engine.retrieve_textual_from_ids
        original_hybrid = self.engine.hybrid_retrieve
        original_scrape = self.engine.scrape_url
        original_generate = self.engine.generate_answer

        def classify(query: str) -> str:
            started = time.perf_counter()
            result = original_classify(query)
            duration = elapsed_ms(started)
            self.trace.task = result
            self.trace.classification_ms += duration
            self.trace.spans.append(Span("classification", duration))
            return result

        def retrieve_ids(parent_ids: list[str]) -> list[str]:
            started = time.perf_counter()
            result = original_retrieve_ids(parent_ids)
            duration = elapsed_ms(started)
            if not self.inside_hybrid:
                self.trace.evidence.extend(result)
                self.trace.retrieval_ms += duration
                self.trace.spans.append(Span("selected_text_retrieval", duration))
            return result

        def hybrid(query: str, k: int = 4) -> list[str]:
            started = time.perf_counter()
            self.inside_hybrid = True
            try:
                result = original_hybrid(query, k=k)
            finally:
                self.inside_hybrid = False
            duration = elapsed_ms(started)
            self.trace.evidence.extend(result)
            self.trace.retrieval_ms += duration
            self.trace.spans.append(Span("hybrid_retrieval", duration))
            return result

        def scrape(url: str) -> str:
            started = time.perf_counter()
            result = original_scrape(url)
            duration = elapsed_ms(started)
            self.trace.evidence.append(result)
            self.trace.retrieval_ms += duration
            self.trace.spans.append(Span("url_retrieval", duration))
            return result

        def generate(context: str, query: str, task: str) -> str:
            started = time.perf_counter()
            result = original_generate(context, query, task)
            duration = elapsed_ms(started)
            self.trace.generation_ms += duration
            self.trace.spans.append(Span("generation", duration))
            return result

        self._replace("classify_task", classify)
        self._replace("retrieve_textual_from_ids", retrieve_ids)
        self._replace("hybrid_retrieve", hybrid)
        self._replace("scrape_url", scrape)
        self._replace("generate_answer", generate)
        return self.trace

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        for name, original in self.originals.items():
            setattr(self.engine, name, original)
        return None


def elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1_000, 3)


def load_cases(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def filter_cases(
    cases: list[dict[str, Any]],
    case_ids: set[str],
    categories: set[str],
    limit: int | None,
) -> list[dict[str, Any]]:
    selected = [
        case
        for case in cases
        if (not case_ids or case["id"] in case_ids)
        and (not categories or case["category"] in categories)
    ]
    return selected[:limit] if limit is not None else selected


def source_id_map(engine: Any) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    for parent_id, metadata in engine.parent_data_map.items():
        if metadata.get("evidence") != "textual":
            continue
        mapping.setdefault(str(metadata["source"]), []).append(parent_id)
    return mapping


def image_id_map(engine: Any) -> dict[str, str]:
    return {str(image["name"]): str(image["id"]) for image in engine.visual_memory}


def resolve_selected_ids(
    case: dict[str, Any],
    text_sources: dict[str, list[str]],
    image_sources: dict[str, str],
) -> tuple[list[str], list[str]]:
    text_ids: list[str] = []
    for source in case["selected_textual_sources"]:
        text_ids.extend(text_sources.get(source, []))
    image_ids = [
        image_sources[source]
        for source in case["selected_image_sources"]
        if source in image_sources
    ]
    return text_ids, image_ids


def score_answer(answer: str, expected: dict[str, Any]) -> dict[str, Any]:
    normalized = answer.casefold()
    required = expected.get("answer_contains", [])
    excluded = expected.get("answer_excludes", [])
    contains = {token: contains_token(normalized, token) for token in required}
    excludes = {token: not contains_token(normalized, token) for token in excluded}
    observed_refusal = any(marker in normalized for marker in REFUSAL_MARKERS)
    expected_refusal = bool(expected.get("should_refuse", False))
    passed = all(contains.values()) and all(excludes.values())
    if expected_refusal:
        passed = all(excludes.values()) and observed_refusal
    return {
        "passed": passed,
        "required_contains": contains,
        "required_excludes": excludes,
        "expected_refusal": expected_refusal,
        "observed_refusal": observed_refusal,
    }


def contains_token(normalized_answer: str, token: str) -> bool:
    normalized_token = token.casefold().strip()
    if not normalized_token:
        return True
    pattern = rf"(?<!\w){re.escape(normalized_token)}(?!\w)"
    return re.search(pattern, normalized_answer) is not None


def run_query(
    engine: Any,
    query: str,
    selected_text_ids: list[str],
    selected_image_ids: list[str],
) -> dict[str, Any]:
    started = time.perf_counter()
    with EngineInstrumentation(engine) as trace:
        answer = engine.smart_query(query, selected_text_ids, selected_image_ids)
    total_ms = elapsed_ms(started)

    selected_image_context = [
        f"SOURCE: {image['name']}\nEVIDENCE: visual\n{image['description']}"
        for image in engine.visual_memory
        if image["id"] in selected_image_ids
    ]
    trace.evidence.extend(selected_image_context)
    if trace.generation_ms == 0:
        trace.generation_ms = round(
            max(0.0, total_ms - trace.classification_ms - trace.retrieval_ms),
            3,
        )

    return {
        "query": query,
        "answer": answer,
        "task": trace.task,
        "retrieved_evidence": trace.evidence,
        "classification_latency_ms": round(trace.classification_ms, 3),
        "retrieval_latency_ms": round(trace.retrieval_ms, 3),
        "generation_latency_ms": round(trace.generation_ms, 3),
        "total_latency_ms": total_ms,
        "spans": [asdict(span) for span in trace.spans],
    }


def run_case(
    engine: Any,
    case: dict[str, Any],
    text_sources: dict[str, list[str]],
    image_sources: dict[str, str],
) -> dict[str, Any]:
    text_ids, image_ids = resolve_selected_ids(case, text_sources, image_sources)
    turns = case.get("turns", [case["query"]])
    observed_turns: list[dict[str, Any]] = []
    try:
        for query in turns:
            observed_turns.append(run_query(engine, query, text_ids, image_ids))
        final_answer = observed_turns[-1]["answer"]
        score = score_answer(final_answer, case["expected"])
        status = "passed" if score["passed"] else "failed"
        error = None
    except Exception as exc:  # Baseline runner must record legacy failures and continue.
        final_answer = ""
        score = None
        status = "error"
        error = f"{type(exc).__name__}: {exc}"

    return {
        "id": case["id"],
        "category": case["category"],
        "status": status,
        "selected_textual_sources": case["selected_textual_sources"],
        "selected_image_sources": case["selected_image_sources"],
        "expected": case["expected"],
        "score": score,
        "turns": observed_turns,
        "final_answer": final_answer,
        "error": error,
    }


def ingest_fixtures(engine: Any, cases: list[dict[str, Any]]) -> dict[str, Any]:
    from langchain_community.document_loaders import PyPDFLoader

    engine.wipe_all_memory()
    pdf_paths = sorted(
        {
            ROOT / source
            for case in cases
            for source in case["sources"]
            if source.endswith(".pdf")
        }
    )
    image_paths = sorted(
        {
            ROOT / source
            for case in cases
            for source in case["sources"]
            if source.endswith((".png", ".jpg", ".jpeg"))
        }
    )

    ingestion: dict[str, Any] = {"documents": [], "images": []}
    for pdf_path in pdf_paths:
        started = time.perf_counter()
        documents = PyPDFLoader(str(pdf_path)).load()
        for document in documents:
            document.metadata["source"] = pdf_path.name
        engine.process_documents(documents)
        ingestion["documents"].append(
            {
                "source": pdf_path.name,
                "pages": len(documents),
                "latency_ms": elapsed_ms(started),
            }
        )

    for image_path in image_paths:
        started = time.perf_counter()
        description = engine.vision_analyze_and_store(
            image_path.read_bytes(),
            image_path.name,
        )
        ingestion["images"].append(
            {
                "source": image_path.name,
                "description": description,
                "latency_ms": elapsed_ms(started),
            }
        )
    return ingestion


def build_summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    statuses: dict[str, int] = {"passed": 0, "failed": 0, "error": 0}
    for result in results:
        statuses[result["status"]] += 1
    latencies = [
        turn["total_latency_ms"]
        for result in results
        for turn in result["turns"]
    ]
    return {
        "cases": len(results),
        **statuses,
        "average_total_latency_ms": round(sum(latencies) / len(latencies), 3)
        if latencies
        else None,
    }


def build_payload(
    args: argparse.Namespace,
    started_at: datetime,
    ingestion: dict[str, Any],
    results: list[dict[str, Any]],
    complete: bool,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "complete": complete,
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(UTC).isoformat() if complete else None,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "text_model": "fast-llama",
            "embedding_model": "nomic-embed-text:v1.5",
            "vision_model": "moondream:latest",
        },
        "dataset": str(args.dataset.relative_to(ROOT)),
        "ingestion": ingestion,
        "summary": build_summary(results),
        "results": results,
    }


def write_payload(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def configure_runner_model_timeouts(engine: Any, timeout_seconds: float) -> None:
    """Bound runner-only Ollama HTTP calls without changing the frozen app defaults."""
    from langchain_ollama import ChatOllama

    engine.LLM = ChatOllama(
        model="fast-llama",
        temperature=0,
        sync_client_kwargs={"timeout": timeout_seconds},
    )
    engine.VISION_LLM = ChatOllama(
        model="moondream:latest",
        temperature=0,
        sync_client_kwargs={"timeout": timeout_seconds},
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--case-id", action="append", default=[])
    parser.add_argument("--category", action="append", default=[])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--model-timeout-seconds",
        type=float,
        default=DEFAULT_MODEL_TIMEOUT_SECONDS,
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cases = load_cases(args.dataset)
    cases = filter_cases(cases, set(args.case_id), set(args.category), args.limit)
    if not cases:
        print("No baseline cases matched the requested filters.", file=sys.stderr)
        return 2
    if args.dry_run:
        print(f"PASS: loaded {len(cases)} baseline cases")
        return 0

    sys.path.insert(0, str(ROOT))
    from legacy import advanced_engine as engine

    configure_runner_model_timeouts(engine, args.model_timeout_seconds)
    started_at = datetime.now(UTC)
    ingestion = ingest_fixtures(engine, cases)
    text_sources = source_id_map(engine)
    image_sources = image_id_map(engine)
    results: list[dict[str, Any]] = []
    partial_output = args.output.with_suffix(args.output.suffix + ".partial")
    for index, case in enumerate(cases, start=1):
        print(f"[{index}/{len(cases)}] {case['id']} ({case['category']})", flush=True)
        result = run_case(engine, case, text_sources, image_sources)
        results.append(result)
        print(f"  -> {result['status']}", flush=True)
        write_payload(
            partial_output,
            build_payload(args, started_at, ingestion, results, complete=False),
        )

    payload = build_payload(args, started_at, ingestion, results, complete=True)
    write_payload(args.output, payload)
    partial_output.unlink(missing_ok=True)
    print(json.dumps(payload["summary"], indent=2))
    print(f"Results: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
