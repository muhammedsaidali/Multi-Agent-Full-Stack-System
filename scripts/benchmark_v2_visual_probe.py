"""Probe local vision understanding on source-checked public diagram questions.

This is an isolated model probe, not an end-to-end RAG or citation benchmark.
The caller supplies a rendered preview of the SHA-verified source PDF.
"""

from __future__ import annotations

import argparse
import base64
import json
import time
from pathlib import Path

import httpx


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path("evaluations/datasets/benchmark-v2/visual_cases.jsonl"),
    )
    parser.add_argument("--ollama", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default="moondream:latest")
    parser.add_argument("--mode", choices=("generate", "chat"), default="generate")
    parser.add_argument("--timeout-seconds", type=float, default=120)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    encoded = base64.b64encode(args.image.read_bytes()).decode("ascii")
    cases = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines()]
    results: list[dict[str, object]] = []
    with httpx.Client(base_url=args.ollama, timeout=args.timeout_seconds) as client:
        for case in cases:
            started = time.monotonic()
            try:
                prompt = (
                    "Use only the visible image. If unclear, say uncertain. "
                    f"{case['question']}"
                )
                if args.mode == "chat":
                    endpoint = "/api/chat"
                    request = {
                        "model": args.model,
                        "messages": [{"role": "user", "content": prompt, "images": [encoded]}],
                        "stream": False,
                    }
                else:
                    endpoint = "/api/generate"
                    request = {
                        "model": args.model,
                        "prompt": prompt,
                        "images": [encoded],
                        "stream": False,
                    }
                response = client.post(
                    endpoint,
                    json=request,
                )
                response.raise_for_status()
                payload = response.json()
                answer = (
                    payload["message"]["content"] if args.mode == "chat" else payload["response"]
                ).strip()
                result = {
                    "query_id": case["query_id"],
                    "status": "completed" if answer else "empty_response",
                    "seconds": round(time.monotonic() - started, 3),
                    "answer": answer,
                    "expected_answer": case["expected_answer"],
                    "done_reason": payload.get("done_reason"),
                    "prompt_eval_count": payload.get("prompt_eval_count"),
                    "eval_count": payload.get("eval_count"),
                }
            except (httpx.HTTPError, KeyError, ValueError) as error:
                result = {
                    "query_id": case["query_id"],
                    "status": "failed",
                    "seconds": round(time.monotonic() - started, 3),
                    "error_type": type(error).__name__,
                }
            results.append(result)
            print(json.dumps(result), flush=True)
    if args.output is not None:
        with args.output.open("x", encoding="utf-8") as output:
            json.dump(results, output, indent=2)
            output.write("\n")


if __name__ == "__main__":
    main()
