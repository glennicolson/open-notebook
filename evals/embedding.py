"""A deterministic embedding model for offline evaluation.

Hashed bag of words: each word (and each pair of neighbouring words, at half
weight) is hashed to one of ``dimensions`` buckets with a sign, and the vector
is L2-normalised. Two texts are close when they share words. It knows nothing
about meaning, so it is a floor for vector search, not a stand-in for a real
model: the numbers it produces are only comparable with its own baseline.
"""

import hashlib
import math
import re
from typing import List

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STOPWORDS = frozenset(
    "a an and are as at be by did do does for from has have how in is it its of on "
    "or that the this to was were what when where which who why will with".split()
)
_SUFFIXES = ("ing", "ed", "es", "s")


def words(text: str) -> List[str]:
    """Lower-cased content words with a crude suffix strip."""
    result = []
    for word in _WORD_RE.findall(text.casefold()):
        if word in _STOPWORDS:
            continue
        for suffix in _SUFFIXES:
            if len(word) - len(suffix) >= 3 and word.endswith(suffix):
                word = word[: -len(suffix)]
                break
        result.append(word)
    return result


class HashedBagOfWordsEmbedding:
    """Implements the part of the embedding-model interface the app uses."""

    provider = "eval"

    def __init__(self, dimensions: int = 512) -> None:
        self.dimensions = dimensions
        self.model_name = f"hashed-bow-{dimensions}"

    def _add(self, vector: List[float], feature: str, weight: float) -> None:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        sign = 1.0 if value & 1 else -1.0
        vector[(value >> 1) % self.dimensions] += sign * weight

    def embed_one(self, text: str) -> List[float]:
        vector = [0.0] * self.dimensions
        tokens = words(text)
        for token in tokens:
            self._add(vector, token, 1.0)
        for first, second in zip(tokens, tokens[1:]):
            self._add(vector, f"{first} {second}", 0.5)
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            # Cosine similarity is undefined for a zero vector.
            vector[0] = 1.0
            return vector
        return [value / norm for value in vector]

    def embed(self, texts: List[str]) -> List[List[float]]:
        return [self.embed_one(text) for text in texts]

    async def aembed(self, texts: List[str]) -> List[List[float]]:
        return self.embed(texts)
