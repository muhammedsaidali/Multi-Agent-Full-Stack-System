"""Tests for complete, tenant-filterable retrieval contracts."""

from uuid import UUID

import pytest
from pydantic import ValidationError

from packages.retrieval import EvidenceModality, RetrievalPayload, RetrievalScope

USER_ID = UUID("10000000-0000-0000-0000-000000000001")
WORKSPACE_ID = UUID("20000000-0000-0000-0000-000000000002")
DOCUMENT_ID = UUID("30000000-0000-0000-0000-000000000003")
VERSION_ID = UUID("40000000-0000-0000-0000-000000000004")
PAGE_ID = UUID("50000000-0000-0000-0000-000000000005")
PARENT_ID = UUID("60000000-0000-0000-0000-000000000006")
CHILD_ID = UUID("70000000-0000-0000-0000-000000000007")
VISUAL_ID = UUID("80000000-0000-0000-0000-000000000008")


def _text_payload(**overrides: object) -> RetrievalPayload:
    values: dict[str, object] = {
        "point_id": CHILD_ID,
        "authorized_user_ids": (USER_ID,),
        "workspace_id": WORKSPACE_ID,
        "document_id": DOCUMENT_ID,
        "document_version_id": VERSION_ID,
        "document_page_id": PAGE_ID,
        "page_number": 3,
        "evidence_id": CHILD_ID,
        "parent_id": PARENT_ID,
        "child_chunk_id": CHILD_ID,
        "modality": EvidenceModality.TEXT,
        "stable_id": "stable-child-7",
        "content": "Searchable and page-traceable evidence.",
        "token_count": 8,
        "embedding_model_version": "nomic-embed-text:v1.5",
    }
    values.update(overrides)
    return RetrievalPayload.model_validate(values)


def test_text_payload_serializes_every_filter_and_traceability_key() -> None:
    payload = _text_payload()

    serialized = payload.to_qdrant_payload()

    assert serialized == {
        "authorized_user_ids": [str(USER_ID)],
        "workspace_id": str(WORKSPACE_ID),
        "document_id": str(DOCUMENT_ID),
        "document_version_id": str(VERSION_ID),
        "document_page_id": str(PAGE_ID),
        "page_number": 3,
        "evidence_id": str(CHILD_ID),
        "parent_id": str(PARENT_ID),
        "child_chunk_id": str(CHILD_ID),
        "visual_asset_id": None,
        "modality": "text",
        "stable_id": "stable-child-7",
        "content": "Searchable and page-traceable evidence.",
        "token_count": 8,
        "embedding_model_version": "nomic-embed-text:v1.5",
        "deleted": False,
    }


def test_visual_payload_has_separate_identity_and_modality() -> None:
    payload = _text_payload(
        point_id=VISUAL_ID,
        evidence_id=VISUAL_ID,
        parent_id=VISUAL_ID,
        child_chunk_id=None,
        visual_asset_id=VISUAL_ID,
        modality=EvidenceModality.VISUAL,
        stable_id="visual-8",
    )

    assert payload.to_qdrant_payload()["visual_asset_id"] == str(VISUAL_ID)
    assert payload.to_qdrant_payload()["modality"] == "visual"


@pytest.mark.parametrize(
    "overrides",
    [
        {"authorized_user_ids": ()},
        {"authorized_user_ids": (USER_ID, USER_ID)},
        {"page_number": None},
        {"document_page_id": None},
        {"visual_asset_id": VISUAL_ID},
        {"evidence_id": VISUAL_ID},
    ],
)
def test_invalid_text_payload_cannot_lose_isolation_or_traceability(
    overrides: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        _text_payload(**overrides)


def test_retrieval_scope_carries_all_access_and_selection_filters() -> None:
    scope = RetrievalScope(
        user_id=USER_ID,
        workspace_id=WORKSPACE_ID,
        selected_document_ids=(DOCUMENT_ID,),
        selected_version_ids=(VERSION_ID,),
        modalities=frozenset({EvidenceModality.TEXT}),
    )

    assert scope.user_id == USER_ID
    assert scope.workspace_id == WORKSPACE_ID
    assert scope.selected_document_ids == (DOCUMENT_ID,)
    assert scope.selected_version_ids == (VERSION_ID,)
    assert scope.modalities == frozenset({EvidenceModality.TEXT})
    assert scope.include_deleted is False


@pytest.mark.parametrize(
    "values",
    [
        {"modalities": frozenset()},
        {"selected_document_ids": (DOCUMENT_ID, DOCUMENT_ID)},
        {"selected_version_ids": (VERSION_ID, VERSION_ID)},
    ],
)
def test_retrieval_scope_rejects_ambiguous_filters(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        RetrievalScope(user_id=USER_ID, workspace_id=WORKSPACE_ID, **values)
