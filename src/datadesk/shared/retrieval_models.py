"""The retrieval model port: embeddings and reranking (ADR-0002, ADR-0003).

Domains depend on these types only; the Voyage adapter and its HTTP live in
`datadesk.llm`. Every result names the model that produced it, because a stored
vector is only comparable with vectors from the same model and dimension.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

# Embedding models encode a question and a document slightly differently.
InputType = Literal["query", "document"]


class RetrievalModelError(Exception):
    """The provider failed or returned something unusable."""


@dataclass(frozen=True)
class Embeddings:
    vectors: tuple[tuple[float, ...], ...]  # one per input text, in input order
    model: str
    dimensions: int
    total_tokens: int


@dataclass(frozen=True)
class RerankScore:
    index: int  # position of the document in the list that was sent
    score: float  # relevance to the query: an ordering signal, not truth or authority


@dataclass(frozen=True)
class Reranked:
    scores: tuple[RerankScore, ...]  # best first
    model: str
    total_tokens: int


class Embedder(Protocol):
    model: str
    dimensions: int

    def embed(self, texts: Sequence[str], input_type: InputType) -> Embeddings: ...


class Reranker(Protocol):
    model: str

    def rerank(self, query: str, documents: Sequence[str]) -> Reranked: ...
