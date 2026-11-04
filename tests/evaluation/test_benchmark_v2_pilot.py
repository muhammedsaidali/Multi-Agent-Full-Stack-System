"""Guard the page-level pilot metric against misleading cross-document scoring."""

from types import SimpleNamespace

from scripts.benchmark_v2_retrieval import _score


def _point(document_id: str, page_number: int) -> SimpleNamespace:
    return SimpleNamespace(
        payload=SimpleNamespace(document_id=document_id, page_number=page_number)
    )


def test_cross_document_page_recall_requires_both_targets() -> None:
    expected = {("doc-a", 2), ("doc-b", 4)}

    assert _score([_point("doc-a", 2), _point("doc-a", 2)], expected) == {
        "recall_at_5": 0.5,
        "mrr_at_5": 1.0,
    }


def test_mrr_and_recall_are_bounded_to_top_five() -> None:
    expected = {("doc-a", 2)}
    points = [_point("noise", page) for page in range(1, 6)] + [_point("doc-a", 2)]

    assert _score(points, expected) == {"recall_at_5": 0.0, "mrr_at_5": 0.0}
