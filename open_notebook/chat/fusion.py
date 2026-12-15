"""Reciprocal rank fusion (RRF), shared by notebook chat and Library Chat.

Vector similarity and BM25 scores live on different scales, so they are not
added up. Each ranking contributes ``1 / (k + rank)`` for every item it holds;
an item found by both rankers rises above one found by only one of them.
``k = 60`` is the constant from the original RRF paper and the eval harness.
"""

from typing import Dict, Hashable, Iterable, List, Sequence, Tuple, TypeVar

RRF_K = 60

T = TypeVar("T", bound=Hashable)


def _dedupe(ranking: Iterable[T]) -> List[T]:
    return list(dict.fromkeys(ranking))


def rrf_scores(rankings: Sequence[Sequence[T]], k: int = RRF_K) -> Dict[T, float]:
    """RRF score of every item in any ranking (first occurrence counts)."""
    scores: Dict[T, float] = {}
    for ranking in rankings:
        for position, item in enumerate(_dedupe(ranking), start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + position)
    return scores


def rrf_fuse(rankings: Sequence[Sequence[T]], k: int = RRF_K) -> List[Tuple[T, float]]:
    """Fuse ranked lists into one, best first, as ``(item, score)`` pairs.

    Ties keep the order of first appearance across the rankings, so the result
    is deterministic.
    """
    scores = rrf_scores(rankings, k)
    first_seen = {item: index for index, item in enumerate(scores)}
    ordered = sorted(scores, key=lambda item: (-scores[item], first_seen[item]))
    return [(item, scores[item]) for item in ordered]


def max_rrf_score(rankers: int, k: int = RRF_K) -> float:
    """The best possible RRF score: first place in every ranking."""
    return rankers / (k + 1)
