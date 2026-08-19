"""TC-8.1, TC-8.2, and TC-8.6 for deterministic retrieval fusion."""

from uuid import UUID

import pytest

from packages.retrieval import (
    EvidenceModality,
    RetrievalChannel,
    RetrievalPayload,
    RetrievedCandidate,
    deduplicate_by_parent,
    reciprocal_rank_fusion,
)
from packages.retrieval.fusion import FusionError

USER_ID = UUID("10000000-0000-0000-0000-000000000001")
WORKSPACE_ID = UUID("20000000-0000-0000-0000-000000000002")
DOCUMENT_ID = UUID("30000000-0000-0000-0000-000000000003")
VERSION_ID = UUID("40000000-0000-0000-0000-000000000004")
PAGE_ID = UUID("50000000-0000-0000-0000-000000000005")


def _candidate(
    ordinal: int,
    *,
    channel: RetrievalChannel,
    rank: int,
    parent_ordinal: int | None = None,
) -> RetrievedCandidate:
    point_id = UUID(f"70000000-0000-0000-0000-{ordinal:012d}")
    parent_id = UUID(f"60000000-0000-0000-0000-{(parent_ordinal or ordinal):012d}")
    payload = RetrievalPayload(
        point_id=point_id,
        authorized_user_ids=(USER_ID,),
        workspace_id=WORKSPACE_ID,
        document_id=DOCUMENT_ID,
        document_version_id=VERSION_ID,
        document_page_id=PAGE_ID,
        page_number=1,
        evidence_id=point_id,
        parent_id=parent_id,
        child_chunk_id=point_id,
        modality=EvidenceModality.TEXT,
        stable_id=f"child-{ordinal}",
        content=f"Evidence {ordinal}",
        token_count=2,
        embedding_model_version="test-v1",
    )
    return RetrievedCandidate(
        point_id=point_id,
        channel=channel,
        rank=rank,
        score=1.0 / rank,
        payload=payload,
    )


def test_rrf_matches_manual_calculation() -> None:
    dense_a = _candidate(1, channel=RetrievalChannel.DENSE, rank=1)
    dense_b = _candidate(2, channel=RetrievalChannel.DENSE, rank=2)
    sparse_b = dense_b.model_copy(
        update={"channel": RetrievalChannel.SPARSE, "rank": 1, "score": 0.9}
    )
    sparse_c = _candidate(3, channel=RetrievalChannel.SPARSE, rank=2)

    fused = reciprocal_rank_fusion(
        {
            RetrievalChannel.DENSE: (dense_a, dense_b),
            RetrievalChannel.SPARSE: (sparse_b, sparse_c),
        },
        rank_constant=60,
    )

    assert [item.point_id for item in fused] == [
        dense_b.point_id,
        dense_a.point_id,
        sparse_c.point_id,
    ]
    assert fused[0].rrf_score == pytest.approx((1 / 62) + (1 / 61))
    assert fused[1].rrf_score == pytest.approx(1 / 61)
    assert fused[2].rrf_score == pytest.approx(1 / 62)
    assert fused[0].channel_ranks == {
        RetrievalChannel.DENSE: 2,
        RetrievalChannel.SPARSE: 1,
    }


def test_parent_deduplication_keeps_best_child_and_rank_order() -> None:
    dense = (
        _candidate(1, channel=RetrievalChannel.DENSE, rank=1, parent_ordinal=10),
        _candidate(2, channel=RetrievalChannel.DENSE, rank=2, parent_ordinal=10),
        _candidate(3, channel=RetrievalChannel.DENSE, rank=3, parent_ordinal=30),
    )

    fused = reciprocal_rank_fusion({RetrievalChannel.DENSE: dense})
    deduplicated = deduplicate_by_parent(fused)

    assert [item.point_id for item in deduplicated] == [dense[0].point_id, dense[2].point_id]


def test_equal_rrf_scores_use_stable_point_order_independent_of_input() -> None:
    later = _candidate(9, channel=RetrievalChannel.DENSE, rank=1)
    earlier = _candidate(8, channel=RetrievalChannel.SPARSE, rank=1)

    first = reciprocal_rank_fusion(
        {
            RetrievalChannel.DENSE: (later,),
            RetrievalChannel.SPARSE: (earlier,),
        }
    )
    second = reciprocal_rank_fusion(
        {
            RetrievalChannel.SPARSE: (earlier,),
            RetrievalChannel.DENSE: (later,),
        }
    )

    expected = [earlier.point_id, later.point_id]
    assert [item.point_id for item in first] == expected
    assert [item.point_id for item in second] == expected


def test_fusion_rejects_invalid_constant_channel_or_duplicate() -> None:
    dense = _candidate(1, channel=RetrievalChannel.DENSE, rank=1)
    sparse = dense.model_copy(update={"channel": RetrievalChannel.SPARSE})

    with pytest.raises(FusionError, match="positive"):
        reciprocal_rank_fusion({RetrievalChannel.DENSE: (dense,)}, rank_constant=0)
    with pytest.raises(FusionError, match="does not match"):
        reciprocal_rank_fusion({RetrievalChannel.DENSE: (sparse,)})
    with pytest.raises(FusionError, match="duplicate"):
        reciprocal_rank_fusion({RetrievalChannel.DENSE: (dense, dense)})
