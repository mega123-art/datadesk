"""Offline, deterministic stand-ins for embeddings and reranking (tests only).

FakeEmbedder hashes each word to one of `dimensions` positions: texts sharing words
get close vectors, so semantic-search tests behave like the real thing, roughly.
FakeReranker scores a document by the share of the query's words it contains.
"""

import hashlib
import math
import re
from collections.abc import Sequence

from datadesk.shared.retrieval_models import Embeddings, InputType, Reranked, RerankScore

_WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


class FakeEmbedder:
    def __init__(self, model: str = "fake-embed", dimensions: int = 1024) -> None:
        self.model = model
        self.dimensions = dimensions
        self.calls: list[tuple[tuple[str, ...], InputType]] = []

    def embed(self, texts: Sequence[str], input_type: InputType) -> Embeddings:
        self.calls.append((tuple(texts), input_type))
        return Embeddings(
            tuple(self._vector(t) for t in texts), self.model, self.dimensions, total_tokens=0
        )

    def _vector(self, text: str) -> tuple[float, ...]:
        counts = [0.0] * self.dimensions
        # sha256, not hash(): Python's hash() changes between runs.
        for word in _words(text) or ["<empty>"]:
            counts[int(hashlib.sha256(word.encode()).hexdigest(), 16) % self.dimensions] += 1
        norm = math.sqrt(sum(c * c for c in counts))
        return tuple(c / norm for c in counts)


class FakeReranker:
    def __init__(self, model: str = "fake-rerank") -> None:
        self.model = model
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    def rerank(self, query: str, documents: Sequence[str]) -> Reranked:
        self.calls.append((query, tuple(documents)))
        wanted = set(_words(query))
        scores = [
            RerankScore(i, len(wanted & set(_words(d))) / len(wanted) if wanted else 0.0)
            for i, d in enumerate(documents)
        ]
        # Best first; ties keep the original order, so results are reproducible.
        return Reranked(tuple(sorted(scores, key=lambda s: -s.score)), self.model, 0)
