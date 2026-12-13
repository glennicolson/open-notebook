"""Ranking metrics over ranked lists of ids. All return values in [0, 1]."""

import math
from typing import Dict, Iterable, List, Mapping, Sequence


def dedupe(ranked: Iterable[str]) -> List[str]:
    """Keep each id's first (best) position."""
    return list(dict.fromkeys(ranked))


def recall_at_k(ranked: Sequence[str], relevant: Iterable[str], k: int) -> float:
    """Share of the relevant ids found in the first ``k`` results."""
    wanted = set(relevant)
    if not wanted:
        return 0.0
    return len(wanted & set(dedupe(ranked)[:k])) / len(wanted)


def reciprocal_rank(ranked: Sequence[str], relevant: Iterable[str]) -> float:
    """1 / rank of the first relevant id; 0 when none is returned."""
    wanted = set(relevant)
    for position, item in enumerate(dedupe(ranked), start=1):
        if item in wanted:
            return 1.0 / position
    return 0.0


def ndcg_at_k(ranked: Sequence[str], gains: Mapping[str, float], k: int) -> float:
    """Normalised discounted cumulative gain with the given per-id gains."""
    ideal = sorted((gain for gain in gains.values() if gain > 0), reverse=True)[:k]
    best = sum(gain / math.log2(position + 1) for position, gain in enumerate(ideal, 1))
    if best == 0.0:
        return 0.0
    actual = sum(
        gains.get(item, 0.0) / math.log2(position + 1)
        for position, item in enumerate(dedupe(ranked)[:k], 1)
    )
    return actual / best


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[str]], constant: int = 60
) -> List[str]:
    """Fuse ranked lists: score(id) = sum of 1 / (constant + rank). Ties keep
    the order of first appearance, so the result is deterministic."""
    scores: Dict[str, float] = {}
    for ranking in rankings:
        for position, item in enumerate(dedupe(ranking), start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (constant + position)
    order = {item: index for index, item in enumerate(scores)}
    return sorted(scores, key=lambda item: (-scores[item], order[item]))


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0
