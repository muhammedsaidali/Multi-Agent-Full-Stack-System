"""Run a page-level dense/sparse/RRF pilot on the ingested public corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from packages.config import load_retrieval_settings, load_settings
from packages.models import create_model_gateway
from packages.retrieval import (
    DenseVectorKind,
    EvidenceModality,
    GatewayPairwiseScorer,
    HashedTermFrequencyEncoder,
    RetrievalScope,
    deduplicate_by_parent,
    reciprocal_rank_fusion,
    rerank_candidates,
)
from packages.retrieval.contracts import RetrievalChannel
from packages.storage import QdrantVectorStore, create_qdrant_client


def _score(points: list[object], expected: set[tuple[str, int]]) -> dict[str, float]:
    hits = [
        (str(point.payload.document_id), point.payload.page_number)  # type: ignore[attr-defined]
        for point in points[:5]
    ]
    first = next((index for index, hit in enumerate(hits, 1) if hit in expected), None)
    return {
        "recall_at_5": len(set(hits) & expected) / len(expected),
        "mrr_at_5": 1 / first if first else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-id", type=UUID, required=True)
    parser.add_argument("--document", action="append", required=True, help="source_id=UUID")
    parser.add_argument("--rerank", action="store_true")
    parser.add_argument("--rerank-provider", choices=("ollama", "groq"), default="ollama")
    parser.add_argument("--rerank-limit", type=int, default=20)
    parser.add_argument("--query-id", help="run one labeled query for diagnosis")
    parser.add_argument("--output", type=Path, help="create a machine-readable run artifact")
    args = parser.parse_args()
    document_ids = dict(item.split("=", 1) for item in args.document)
    cases_path = Path("evaluations/datasets/benchmark-v2/source_cases.jsonl")
    manifest_path = Path("evaluations/datasets/benchmark-v2/sources.json")
    cases = [
        json.loads(line)
        for line in cases_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if args.query_id:
        cases = [case for case in cases if case["query_id"] == args.query_id]
        if not cases:
            raise ValueError("unknown query ID")
    settings = load_retrieval_settings()
    client = create_qdrant_client(settings)
    try:
        indexed, _ = client.scroll(
            collection_name=settings.qdrant_collection_name,
            scroll_filter={
                "must": [{"key": "workspace_id", "match": {"value": str(args.workspace_id)}}]
            },
            limit=1,
            with_payload=True,
            with_vectors=False,
        )
        if not indexed or not indexed[0].payload:
            raise RuntimeError("benchmark workspace has no indexed evidence")
        user_id = UUID(indexed[0].payload["authorized_user_ids"][0])
        page_counts: dict[tuple[str, int], int] = {}
        offset = None
        while True:
            points, offset = client.scroll(
                collection_name=settings.qdrant_collection_name,
                scroll_filter={
                    "must": [{"key": "workspace_id", "match": {"value": str(args.workspace_id)}}]
                },
                limit=256,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            for point in points:
                if point.payload and point.payload.get("modality") == "text":
                    key = (str(point.payload["document_id"]), int(point.payload["page_number"]))
                    page_counts[key] = page_counts.get(key, 0) + 1
            if offset is None:
                break
        store = QdrantVectorStore(client, settings)
        gateway = create_model_gateway(settings=load_settings())
        model_settings = load_settings()
        scorer = None
        if args.rerank:
            scorer_gateway = (
                gateway
                if args.rerank_provider == "ollama"
                else create_model_gateway(settings=model_settings, provider_name="groq")
            )
            model_version = (
                model_settings.ollama_text_model
                if args.rerank_provider == "ollama"
                else model_settings.groq_text_model
            )
            scorer = GatewayPairwiseScorer(scorer_gateway, model_version=model_version)
        sparse_encoder = HashedTermFrequencyEncoder(
            bucket_count=settings.retrieval_sparse_hash_buckets
        )
        samples: list[dict[str, object]] = []
        scores: dict[str, list[dict[str, float]]] = {"dense": [], "sparse": [], "fused": []}
        aggregates: list[dict[str, object]] = []
        for case in cases:
            selected = tuple(UUID(document_ids[item]) for item in case["selected_source_ids"])
            scope = RetrievalScope(
                user_id=user_id,
                workspace_id=args.workspace_id,
                selected_document_ids=selected,
                modalities=frozenset({EvidenceModality.TEXT}),
            )
            expected = {
                (document_ids[item["source_id"]], item["pdf_page"]) for item in case["source_pages"]
            }
            started = time.perf_counter()
            dense = store.dense_search(
                gateway.generate_embedding(case["question"]),
                scope=scope,
                vector_kind=DenseVectorKind.TEXT,
                limit=20,
            )
            dense_seconds = time.perf_counter() - started
            started = time.perf_counter()
            sparse = store.sparse_search(
                sparse_encoder.embed(case["question"]), scope=scope, limit=20
            )
            sparse_seconds = time.perf_counter() - started
            started = time.perf_counter()
            fused = deduplicate_by_parent(
                reciprocal_rank_fusion(
                    {RetrievalChannel.DENSE: dense, RetrievalChannel.SPARSE: sparse},
                    rank_constant=settings.retrieval_rrf_rank_constant,
                )
            )
            fusion_seconds = time.perf_counter() - started
            scores["dense"].append(_score(list(dense), expected))
            scores["sparse"].append(_score(list(sparse), expected))
            scores["fused"].append(_score(list(fused), expected))
            rerank_result = None
            rerank_seconds = None
            rerank_error = None
            rerank_error_detail = None
            if scorer is not None:
                started = time.perf_counter()
                try:
                    reranked = rerank_candidates(
                        case["question"], fused[: args.rerank_limit], scorer
                    )
                    rerank_result = _score(list(reranked), expected)
                    scores.setdefault("reranked", []).append(rerank_result)
                except Exception as error:
                    # A failed model call is a benchmark outcome, not a missing query.
                    rerank_error = type(error).__name__
                    rerank_error_detail = str(error)
                rerank_seconds = round(time.perf_counter() - started, 3)
            result = {
                "query_id": case["query_id"],
                "category": case["category"],
                "indexed_target_points": sum(page_counts.get(item, 0) for item in expected),
                "indexed_target_pages": sum(page_counts.get(item, 0) > 0 for item in expected),
                "labeled_target_pages": len(expected),
                "dense": scores["dense"][-1],
                "sparse": scores["sparse"][-1],
                "fused": scores["fused"][-1],
                "dense_seconds": round(dense_seconds, 3),
                "sparse_seconds": round(sparse_seconds, 3),
                "fusion_seconds": round(fusion_seconds, 3),
                "reranked": rerank_result,
                "rerank_error": rerank_error,
                "rerank_error_detail": rerank_error_detail,
                "rerank_seconds": rerank_seconds,
            }
            samples.append(result)
            print(json.dumps(result, sort_keys=True), flush=True)
        for method in scores:
            if len(scores[method]) != len(cases):
                incomplete = {
                    "method": method,
                    "query_count": len(cases),
                    "completed_count": len(scores[method]),
                    "status": "incomplete_no_aggregate",
                }
                aggregates.append(incomplete)
                print(json.dumps(incomplete, sort_keys=True), flush=True)
                continue
            aggregate = {
                "method": method,
                "query_count": len(samples),
                "mean_recall_at_5": round(
                    statistics.mean(sample["recall_at_5"] for sample in scores[method]), 4
                ),
                "mean_mrr_at_5": round(
                    statistics.mean(sample["mrr_at_5"] for sample in scores[method]), 4
                ),
            }
            aggregates.append(aggregate)
            print(json.dumps(aggregate, sort_keys=True), flush=True)
        if args.output is not None:
            artifact = {
                "status": "exploratory_pilot_not_held_out",
                "run_utc": datetime.now(UTC).isoformat(),
                "workspace_id": str(args.workspace_id),
                "document_ids": document_ids,
                "cases_sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
                "sources_manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                "embedding_model": model_settings.ollama_embedding_model,
                "rerank_provider": args.rerank_provider if args.rerank else None,
                "rerank_limit": args.rerank_limit if args.rerank else None,
                "sparse_encoder": "hashed_term_frequency_not_bm25",
                "sparse_hash_buckets": settings.retrieval_sparse_hash_buckets,
                "rrf_rank_constant": settings.retrieval_rrf_rank_constant,
                "samples": samples,
                "aggregates": aggregates,
            }
            with args.output.open("x", encoding="utf-8") as output:
                json.dump(artifact, output, indent=2, sort_keys=True)
                output.write("\n")
    finally:
        client.close()


if __name__ == "__main__":
    main()
