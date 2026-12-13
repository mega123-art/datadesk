"""Embedding and reranking port, Voyage adapter and fakes (task 1.10).

The adapter is tested against a mock HTTP server. The live test runs only with
DATADESK_LIVE_RETRIEVAL=1: it sends two short texts to the configured Voyage host.
"""

import json
import math
import os
from typing import Any

import httpx
import pytest

from datadesk.config import Settings
from datadesk.llm.adapters.fake_retrieval import FakeEmbedder, FakeReranker
from datadesk.llm.adapters.voyage import VoyageEmbedder, VoyageHTTP, VoyageReranker
from datadesk.llm.factory import build_retrieval_models
from datadesk.shared.retrieval_models import RetrievalModelError


def _http(handler: Any) -> VoyageHTTP:
    return VoyageHTTP("key-1", client=httpx.Client(transport=httpx.MockTransport(handler)))


def _cosine(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True)) / (
        math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    )


def test_embed_request_and_response_order() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["Authorization"]
        seen["body"] = json.loads(request.content)
        # Rows arrive out of order; the adapter must restore input order.
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.0, 1.0]},
                    {"index": 0, "embedding": [1.0, 0.0]},
                ],
                "usage": {"total_tokens": 7},
            },
        )

    result = VoyageEmbedder(_http(handler), dimensions=2).embed(["first", "second"], "document")
    assert seen["url"] == "https://ai.mongodb.com/v1/embeddings"
    assert seen["auth"] == "Bearer key-1"
    assert seen["body"] == {
        "input": ["first", "second"],
        "model": "voyage-4",
        "input_type": "document",
        "output_dimension": 2,
    }
    assert result.vectors == ((1.0, 0.0), (0.0, 1.0))
    assert (result.model, result.dimensions, result.total_tokens) == ("voyage-4", 2, 7)


def test_embed_sends_batches() -> None:
    sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        texts = json.loads(request.content)["input"]
        sizes.append(len(texts))
        rows = [{"index": i, "embedding": [1.0]} for i in range(len(texts))]
        return httpx.Response(200, json={"data": rows, "usage": {"total_tokens": 1}})

    result = VoyageEmbedder(_http(handler), dimensions=1).embed(["t"] * 130, "document")
    assert sizes == [128, 2]
    assert len(result.vectors) == 130 and result.total_tokens == 2


def test_wrong_dimension_is_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0, 2.0, 3.0]}]})

    with pytest.raises(RetrievalModelError, match="3 dimensions, expected 2"):
        VoyageEmbedder(_http(handler), dimensions=2).embed(["x"], "query")


def test_http_error_keeps_the_provider_message() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": "This API key cannot access this endpoint."})

    with pytest.raises(RetrievalModelError, match="HTTP 403: This API key cannot access"):
        VoyageEmbedder(_http(handler)).embed(["x"], "query")


def test_rerank_orders_best_first() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["model"] == "rerank-3"
        scores = [{"index": 0, "relevance_score": 0.2}, {"index": 1, "relevance_score": 0.9}]
        return httpx.Response(200, json={"data": scores, "usage": {"total_tokens": 5}})

    result = VoyageReranker(_http(handler)).rerank("q", ["a", "b"])
    assert [s.index for s in result.scores] == [1, 0]
    assert result.total_tokens == 5


def test_rerank_must_score_every_document() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "relevance_score": 0.5}]})

    with pytest.raises(RetrievalModelError, match="every document"):
        VoyageReranker(_http(handler)).rerank("q", ["a", "b"])


def test_rerank_of_nothing_makes_no_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    assert VoyageReranker(_http(handler)).rerank("q", []).scores == ()


def test_fake_embedder_is_deterministic_and_word_sensitive() -> None:
    embedder = FakeEmbedder()
    a, b, c = embedder.embed(
        ["net revenue after refunds", "net revenue excluding refunds", "delivery time in days"],
        "document",
    ).vectors
    assert embedder.embed(["net revenue after refunds"], "query").vectors[0] == a
    assert _cosine(a, b) > _cosine(a, c)
    assert len(a) == 1024


def test_fake_reranker_scores_word_overlap() -> None:
    result = FakeReranker().rerank("refund revenue", ["delivery days", "revenue after refund"])
    assert [(s.index, s.score) for s in result.scores] == [(1, 1.0), (0, 0.0)]


def test_factory_needs_a_key() -> None:
    with pytest.raises(RetrievalModelError, match="VOYAGE_API_KEY"):
        build_retrieval_models(Settings(_env_file=None))


@pytest.mark.skipif(
    os.environ.get("DATADESK_LIVE_RETRIEVAL") != "1", reason="set DATADESK_LIVE_RETRIEVAL=1"
)
def test_live_embed_and_rerank() -> None:
    embedder, reranker = build_retrieval_models(Settings())
    vectors = embedder.embed(["money kept after refunds"], "query").vectors
    assert len(vectors[0]) == 1024
    result = reranker.rerank(
        "money kept after refunds",
        ["Delivery time is measured in days", "Net Revenue excludes refunded order value"],
    )
    assert result.scores[0].index == 1
