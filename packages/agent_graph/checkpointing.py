"""Production PostgreSQL checkpoint lifecycle for LangGraph."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import Connection
from psycopg.rows import dict_row
from pydantic import PostgresDsn

_CHECKPOINT_TYPES = (
    "AgentFailure",
    "AgentGraphAuthorization",
    "AgentGraphOutcome",
    "AgentGraphRequest",
    "AgentGraphResult",
    "AgentKind",
    "EvidenceSource",
    "ResearchEvidence",
    "ResearchResult",
    "SupervisorPlan",
    "SynthesisClaim",
    "SynthesisDraft",
    "TrajectoryEvent",
    "TrajectoryStatus",
    "VerificationDecision",
    "VerificationResult",
)


def checkpoint_serializer() -> JsonPlusSerializer:
    """Allow only the graph's explicitly versioned state contracts."""

    return JsonPlusSerializer(
        allowed_msgpack_modules=[
            ("packages.agent_graph.contracts", type_name) for type_name in _CHECKPOINT_TYPES
        ]
    )


@contextmanager
def postgres_checkpointer(database_url: PostgresDsn | str) -> Iterator[PostgresSaver]:
    """Create required tables and yield a durable synchronous checkpointer."""

    connection_string = str(database_url).replace("postgresql+psycopg://", "postgresql://", 1)
    with Connection.connect(
        connection_string,
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
    ) as connection:
        checkpointer = PostgresSaver(connection, serde=checkpoint_serializer())
        checkpointer.setup()
        yield checkpointer
