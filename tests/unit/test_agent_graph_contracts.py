"""Strict Phase 11 graph-contract verification."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from packages.agent_graph.contracts import (
    AgentGraphAuthorization,
    AgentGraphOutcome,
    AgentGraphResult,
    AgentKind,
    EvidenceSource,
    ResearchEvidence,
    SupervisorPlan,
    SynthesisClaim,
    TrajectoryEvent,
    TrajectoryStatus,
)
from packages.agent_graph.security import AgentGraphSecurityError, validate_research_evidence


def test_supervisor_plan_rejects_unbounded_or_duplicate_work() -> None:
    with pytest.raises(ValidationError, match="one to five"):
        SupervisorPlan(
            agents=(AgentKind.DOCUMENT,),
            subqueries=tuple(f"question {index}" for index in range(6)),
            rationale="comparison",
        )
    with pytest.raises(ValidationError, match="unique"):
        SupervisorPlan(
            agents=(AgentKind.DOCUMENT, AgentKind.DOCUMENT),
            subqueries=("question",),
            rationale="duplicate",
        )


def test_authorization_contract_rejects_duplicate_server_scope() -> None:
    document_id = uuid4()
    with pytest.raises(ValidationError, match="authorized"):
        AgentGraphAuthorization(
            user_id=uuid4(),
            workspace_id=uuid4(),
            authorized_document_ids=(document_id, document_id),
        )


def test_web_evidence_requires_an_absolute_https_url() -> None:
    with pytest.raises(ValidationError, match="HTTPS"):
        ResearchEvidence(
            evidence_id=uuid4(),
            source=EvidenceSource.WEB,
            content="unsafe source",
            relevance=0.8,
            url="http://127.0.0.1/private",
        )


def test_final_result_rejects_claims_outside_merged_evidence() -> None:
    evidence = ResearchEvidence(
        evidence_id=uuid4(),
        source=EvidenceSource.DOCUMENT,
        content="approved evidence",
        relevance=0.9,
        workspace_id=uuid4(),
        document_id=uuid4(),
    )
    event = TrajectoryEvent(
        ordinal=1,
        node="complete",
        status=TrajectoryStatus.SUCCEEDED,
        detail="complete",
    )
    with pytest.raises(ValidationError, match="returned evidence"):
        AgentGraphResult(
            run_id=uuid4(),
            outcome=AgentGraphOutcome.ANSWERED,
            answer="unsupported",
            claims=(SynthesisClaim(text="unsupported", evidence_ids=(uuid4(),)),),
            evidence=(evidence,),
            trajectory=(event,),
            retrieval_attempts=1,
            synthesis_revisions=0,
            tool_calls=4,
        )


def test_deterministic_evidence_policy_rejects_workspace_and_private_url_escape() -> None:
    workspace_id = uuid4()
    document_id = uuid4()
    foreign = ResearchEvidence(
        evidence_id=uuid4(),
        source=EvidenceSource.DOCUMENT,
        content="foreign evidence",
        relevance=0.9,
        workspace_id=uuid4(),
        document_id=document_id,
    )
    private_web = ResearchEvidence(
        evidence_id=uuid4(),
        source=EvidenceSource.WEB,
        content="private service",
        relevance=0.9,
        url="https://127.0.0.1/private",
    )

    with pytest.raises(AgentGraphSecurityError, match="permitted documents"):
        validate_research_evidence(
            (foreign,),
            workspace_id=workspace_id,
            permitted_document_ids=(document_id,),
            web_research_enabled=False,
        )
    with pytest.raises(AgentGraphSecurityError, match="non-public"):
        validate_research_evidence(
            (private_web,),
            workspace_id=workspace_id,
            permitted_document_ids=(document_id,),
            web_research_enabled=True,
        )
