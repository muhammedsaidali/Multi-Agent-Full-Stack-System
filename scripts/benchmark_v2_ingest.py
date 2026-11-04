"""Ingest SHA-verified benchmark files into an isolated local workspace.

This deliberately prints only IDs, status, duration, and source hashes. It never
persists a session credential or sends document content to a cloud provider.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import time
from pathlib import Path

import httpx


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf-dir", type=Path, required=True)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("evaluations/datasets/benchmark-v2/sources.json"),
    )
    parser.add_argument("--api", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--timeout-seconds", type=int, default=3600)
    parser.add_argument("--source-id", action="append", help="ingest only selected source IDs")
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    source_files: list[tuple[dict[str, object], Path, bytes, str]] = []
    for source in manifest["sources"]:
        if args.source_id and source["source_id"] not in args.source_id:
            continue
        path = args.pdf_dir / str(source["filename"])
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if digest != source["sha256"] or len(content) != source["size_bytes"]:
            raise ValueError(f"source integrity mismatch: {source['source_id']}")
        source_files.append((source, path, content, digest))
    if not source_files:
        raise ValueError("no benchmark sources selected")
    with httpx.Client(base_url=args.api, timeout=90) as client:
        identity = secrets.token_hex(12)
        account = client.post(
            "/auth/register",
            json={
                "email": f"benchmark-v2-{identity}@example.com",
                "display_name": "Benchmark v2 isolated run",
                "password": secrets.token_urlsafe(32),
            },
        )
        account.raise_for_status()
        client.headers["Authorization"] = f"Bearer {account.json()['access_token']}"
        workspace = client.post("/workspaces", json={"name": f"Benchmark v2 {identity}"})
        workspace.raise_for_status()
        workspace_id = workspace.json()["id"]
        print(f"WORKSPACE_ID={workspace_id}", flush=True)
        for source, path, content, digest in source_files:
            started = time.monotonic()
            media_type = {
                ".pdf": "application/pdf",
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".webp": "image/webp",
            }.get(path.suffix.lower())
            if media_type is None:
                raise ValueError(f"unsupported benchmark source type: {path.suffix}")
            upload = client.post(
                "/documents/upload",
                data={"workspace_id": workspace_id, "title": source["title"]},
                files={"file": (path.name, content, media_type)},
            )
            upload.raise_for_status()
            submission = upload.json()
            print(
                f"SOURCE={source['source_id']} SHA256={digest} "
                f"DOCUMENT_ID={submission['document_id']} "
                f"VERSION_ID={submission['document_version_id']} "
                f"JOB_ID={submission['job_id']}",
                flush=True,
            )
            while True:
                job_response = client.get(
                    f"/ingestion-jobs/{submission['job_id']}",
                    params={"workspace_id": workspace_id},
                )
                job_response.raise_for_status()
                job = job_response.json()
                if job["status"] in {"completed", "failed", "cancelled"}:
                    print(
                        f"RESULT={source['source_id']} STATUS={job['status']} "
                        f"STAGE={job['stage']} ATTEMPTS={job['attempt_count']} "
                        f"SECONDS={time.monotonic() - started:.1f}",
                        flush=True,
                    )
                    if job["status"] != "completed":
                        raise SystemExit(1)
                    break
                if time.monotonic() - started > args.timeout_seconds:
                    raise TimeoutError(f"ingestion timed out for {source['source_id']}")
                time.sleep(5)


if __name__ == "__main__":
    main()
