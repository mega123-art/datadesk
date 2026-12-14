"""Live: the whole path with real models, and the token estimate checked against the
provider's own count (task 1.12, ADR-0003 "Token counting"). Opt-in: it sends the test
world's short made-up texts and one question to the configured providers.

Fails if the estimate undercounts (a package that "fits" could overflow) or overcounts
by more than 60% (budgets would waste most of their space).
"""

import os
from uuid import uuid4

import pytest
import test_retrieval_store as store_tests
from sqlalchemy import Connection

from datadesk.config import Settings
from datadesk.llm.factory import build_provider, build_retrieval_models, build_structured_model
from datadesk.memory.context import build_context
from datadesk.memory.context_text import FORMAT_GUIDE, render
from datadesk.memory.indexing import index_tenant
from datadesk.memory.retrieval import ask
from datadesk.memory.summaries import summarize
from datadesk.persistence.index_store import PostgresIndexStore
from datadesk.persistence.retrieval_store import PostgresRetrievalStore
from datadesk.persistence.summary_store import PostgresSummaryStore
from datadesk.shared.token_counting import EstimatingCounter, measure

world = store_tests.world
LIVE = (
    os.environ.get("DATADESK_LIVE_LLM") == "1" and os.environ.get("DATADESK_LIVE_RETRIEVAL") == "1"
)


@pytest.mark.skipif(not LIVE, reason="set DATADESK_LIVE_LLM=1 and DATADESK_LIVE_RETRIEVAL=1")
def test_live_package_and_token_estimate(conn: Connection, world: dict) -> None:
    settings = Settings()
    embedder, reranker = build_retrieval_models(settings)
    index_tenant("acme", PostgresIndexStore(conn), embedder)
    model = build_structured_model(settings)
    question = "Which Net Revenue definition applies to September 2026?"
    result = ask(
        question,
        "acme",
        store_tests.FINANCE,
        "live-test",
        model,
        PostgresRetrievalStore(conn),
        embedder,
        reranker,
    )
    counter = EstimatingCounter()
    store = PostgresSummaryStore(conn)
    package = build_context(
        result, question, counter, lambda items: summarize(items, "acme", model, store, "live")
    )
    text = render(package)

    ids = {e.item.item_id for e in package.entries}
    assert world["finance"] in ids or world["metric"] in ids
    assert world["sales"] not in ids and world["secret"] not in ids  # filters still hold
    assert package.used_tokens <= package.budget

    provider, spec = build_provider(settings)
    measured = measure(counter, provider, spec, FORMAT_GUIDE, text, f"live:{uuid4()}")
    assert 0 <= measured.error <= 0.6, measured
