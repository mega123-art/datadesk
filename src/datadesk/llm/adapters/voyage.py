"""Voyage embeddings and reranking over HTTP (ADR-0002, ADR-0003).

The same API is served by Voyage (api.voyageai.com) and by MongoDB Atlas
(ai.mongodb.com); a key works only with its own host, so the base URL is a setting.
Text sent here leaves the machine. Retries and provider fallbacks are task 2.8.
"""

from collections.abc import Sequence
from typing import Any

import httpx

from datadesk.shared.retrieval_models import (
    Embeddings,
    InputType,
    Reranked,
    RerankScore,
    RetrievalModelError,
)

MONGODB_BASE_URL = "https://ai.mongodb.com/v1"
BATCH_SIZE = 128  # texts per embedding request, well under the provider's limits


class VoyageHTTP:
    """One key, one host, shared by the embedder and the reranker."""

    def __init__(
        self, api_key: str, base_url: str = MONGODB_BASE_URL, client: httpx.Client | None = None
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._client = client if client is not None else httpx.Client(timeout=60.0)

    def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._client.post(
                self._base_url + path,
                json=body,
                headers={"Authorization": f"Bearer {self._api_key}"},
            )
        except httpx.HTTPError as error:
            raise RetrievalModelError(f"voyage unreachable: {error}") from error
        try:
            data = response.json()
        except ValueError:
            data = None
        if response.status_code != 200 or not isinstance(data, dict):
            detail = data.get("detail") if isinstance(data, dict) else None
            raise RetrievalModelError(
                f"voyage HTTP {response.status_code}: {detail or response.text[:200]}"
            )
        return data


def _tokens(data: dict[str, Any]) -> int:
    return int((data.get("usage") or {}).get("total_tokens", 0))


class VoyageEmbedder:
    def __init__(self, http: VoyageHTTP, model: str = "voyage-4", dimensions: int = 1024) -> None:
        self._http = http
        self.model = model
        self.dimensions = dimensions

    def embed(self, texts: Sequence[str], input_type: InputType) -> Embeddings:
        vectors: list[tuple[float, ...]] = []
        tokens = 0
        for start in range(0, len(texts), BATCH_SIZE):
            batch = list(texts[start : start + BATCH_SIZE])
            data = self._http.post(
                "/embeddings",
                {
                    "input": batch,
                    "model": self.model,
                    "input_type": input_type,
                    "output_dimension": self.dimensions,
                },
            )
            rows = sorted(data.get("data") or [], key=lambda row: row["index"])
            if len(rows) != len(batch):
                raise RetrievalModelError(f"voyage returned {len(rows)} vectors for {len(batch)}")
            for row in rows:
                vector = tuple(float(x) for x in row["embedding"])
                if len(vector) != self.dimensions:
                    raise RetrievalModelError(
                        f"voyage returned {len(vector)} dimensions, expected {self.dimensions}"
                    )
                vectors.append(vector)
            tokens += _tokens(data)
        return Embeddings(tuple(vectors), self.model, self.dimensions, tokens)


class VoyageReranker:
    def __init__(self, http: VoyageHTTP, model: str = "rerank-3") -> None:
        self._http = http
        self.model = model

    def rerank(self, query: str, documents: Sequence[str]) -> Reranked:
        if not documents:
            return Reranked((), self.model, 0)
        data = self._http.post(
            "/rerank", {"query": query, "documents": list(documents), "model": self.model}
        )
        scores = [
            RerankScore(int(row["index"]), float(row["relevance_score"]))
            for row in data.get("data") or []
        ]
        if sorted(s.index for s in scores) != list(range(len(documents))):
            raise RetrievalModelError("voyage rerank did not score every document exactly once")
        ordered = tuple(sorted(scores, key=lambda s: s.score, reverse=True))
        return Reranked(ordered, self.model, _tokens(data))
