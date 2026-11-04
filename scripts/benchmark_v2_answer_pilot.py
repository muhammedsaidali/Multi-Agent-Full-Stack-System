"""Run one public, source-checked answer case through the production graph.

The workspace and documents must be the isolated NIST benchmark corpus. The
output records decisions and citation IDs, not credentials or source passages.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from apps.api.chat_runtime import ProductionAgentGraphExecutor
from packages.agent_graph import AgentGraphAuthorization, AgentGraphRequest
from packages.config import (
    load_agent_graph_settings,
    load_persistence_settings,
    load_retrieval_settings,
    load_settings,
)
from packages.domain import MessageRole, Workspace
from packages.models import create_model_gateway
from packages.storage import create_database_engine, create_session_factory, session_scope
from packages.storage.repositories import (
    AgentRunRepository,
    ConversationRepository,
    DocumentRepository,
    WorkspaceRepository,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-id", type=UUID, required=True)
    parser.add_argument("--document", action="append", required=True, help="source_id=UUID")
    parser.add_argument("--query-id", required=True)
    parser.add_argument("--provider", choices=("ollama", "groq"), default="groq")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    document_ids = dict(item.split("=", 1) for item in args.document)
    cases_path = Path("evaluations/datasets/benchmark-v2/source_cases.jsonl")
    cases = [
        json.loads(line)
        for line in cases_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    case = next((item for item in cases if item["query_id"] == args.query_id), None)
    if case is None:
        raise ValueError("unknown query ID")
    selected = tuple(UUID(document_ids[item]) for item in case["selected_source_ids"])
    settings = load_persistence_settings()
    if str(settings.database_url).rsplit("/", 1)[-1] != "multi_agent":
        raise ValueError("answer pilot must use the isolated workspace in the app database")
    engine = create_database_engine(settings)
    factory = create_session_factory(engine)
    try:
        with session_scope(factory) as session:
            workspace = WorkspaceRepository(session).get(args.workspace_id)
            assert isinstance(workspace, Workspace)
            owner_id = workspace.owner_user_id
            documents = DocumentRepository(session)
            for document_id in selected:
                documents.get(workspace_id=args.workspace_id, document_id=document_id)
            authorized = tuple(document.id for document in documents.list(args.workspace_id))
            conversation = ConversationRepository(session).create(
                workspace_id=args.workspace_id,
                created_by_user_id=owner_id,
                title=f"Benchmark v2 {args.query_id}",
            )
            source = ConversationRepository(session).add_message(
                workspace_id=args.workspace_id,
                conversation_id=conversation.id,
                role=MessageRole.USER,
                content=case["question"],
            )
            conversation_id, source_id = conversation.id, source.id
            run_id = uuid4()
            AgentRunRepository(session).start(
                workspace_id=args.workspace_id,
                conversation_id=conversation_id,
                source_message_id=source_id,
                graph_version=load_agent_graph_settings().agent_graph_version,
                run_id=run_id,
            )
        request = AgentGraphRequest(
            run_id=run_id,
            conversation_id=conversation_id,
            source_message_id=source_id,
            query=case["question"],
            model_provider=args.provider,
            authorization=AgentGraphAuthorization(
                user_id=owner_id,
                workspace_id=args.workspace_id,
                authorized_document_ids=authorized,
                requested_document_ids=selected,
                web_research_enabled=False,
            ),
        )
        model_settings = load_settings()
        retrieval_settings = load_retrieval_settings()
        graph_settings = load_agent_graph_settings()
        configuration = {
            "text_model": (
                model_settings.ollama_text_model
                if args.provider == "ollama"
                else model_settings.groq_text_model
            ),
            "embedding_model": model_settings.ollama_embedding_model,
            "candidate_pool_size": retrieval_settings.retrieval_candidate_pool_size,
            "fused_candidate_limit": retrieval_settings.retrieval_fused_candidate_limit,
            "graph_timeout_seconds": graph_settings.agent_graph_timeout_seconds,
        }
        gateway = create_model_gateway(settings=model_settings)
        started = time.monotonic()
        try:
            result = ProductionAgentGraphExecutor(factory, gateway).execute(request)
        except Exception as error:
            duration = time.monotonic() - started
            with session_scope(factory) as session:
                AgentRunRepository(session).fail(workspace_id=args.workspace_id, run_id=run_id)
            failure_artifact = {
                "status": "execution_failed",
                "run_utc": datetime.now(UTC).isoformat(),
                "query_id": args.query_id,
                "cases_sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
                "workspace_id": str(args.workspace_id),
                "document_ids": [str(item) for item in selected],
                "provider": args.provider,
                "configuration": configuration,
                "expected_answer": case["expected_answer"],
                "expected_decision": case["expected_decision"],
                "error_type": type(error).__name__,
                "seconds": round(duration, 3),
                "run_id": str(run_id),
            }
            with args.output.open("x", encoding="utf-8") as output:
                json.dump(failure_artifact, output, indent=2, sort_keys=True)
                output.write("\n")
            print(json.dumps(failure_artifact, sort_keys=True), flush=True)
            raise SystemExit(1) from None
        duration = time.monotonic() - started
        with session_scope(factory) as session:
            AgentRunRepository(session).persist(
                workspace_id=args.workspace_id,
                conversation_id=conversation_id,
                source_message_id=source_id,
                graph_version=load_agent_graph_settings().agent_graph_version,
                result=result,
            )
            ConversationRepository(session).add_message(
                workspace_id=args.workspace_id,
                conversation_id=conversation_id,
                role=MessageRole.ASSISTANT,
                content=result.answer,
                model_name=args.provider,
            )
        artifact = {
            "status": "single_case_exploratory_pilot",
            "run_utc": datetime.now(UTC).isoformat(),
            "query_id": args.query_id,
            "cases_sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
            "workspace_id": str(args.workspace_id),
            "document_ids": [str(item) for item in selected],
            "provider": args.provider,
            "configuration": configuration,
            "expected_answer": case["expected_answer"],
            "expected_decision": case["expected_decision"],
            "actual_answer": result.answer,
            "actual_outcome": result.outcome.value,
            "claim_count": len(result.claims),
            "evidence_count": len(result.evidence),
            "failed_agents": [item.agent.value for item in result.failures],
            "retrieval_attempts": result.retrieval_attempts,
            "tool_calls": result.tool_calls,
            "seconds": round(duration, 3),
            "run_id": str(result.run_id),
        }
        with args.output.open("x", encoding="utf-8") as output:
            json.dump(artifact, output, indent=2, sort_keys=True)
            output.write("\n")
        print(json.dumps(artifact, sort_keys=True), flush=True)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
