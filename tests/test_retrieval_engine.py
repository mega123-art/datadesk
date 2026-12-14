"""The retrieval engine (task 1.10, 7.12 §4, §8, §14-16): fusion, groups, the request
built from an interpretation, traces without content, and question-to-result.

Offline: fake embedder, fake reranker and a scripted model behind the real gateway.
"""

import json
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
import test_retrieval_store as store_tests
from sqlalchemy import Connection, text

from datadesk.llm.adapters.fake import FakeProvider
from datadesk.llm.adapters.fake_retrieval import FakeReranker
from datadesk.llm.structured import StructuredGateway
from datadesk.memory.retrieval import (
    Candidate,
    ask,
    build_request,
    fuse,
    group_for,
    retrieve,
)
from datadesk.memory.retrieval_contracts import EntityMention, QueryInterpretation
from datadesk.persistence.retrieval_store import PostgresRetrievalStore
from datadesk.shared.model_gateway import ModelSpec
from datadesk.shared.retrieval_models import RetrievalModelError

world = store_tests.world  # the shared fixture: two workspaces, statuses, a second tenant
FINANCE = store_tests.FINANCE
EMBEDDER = store_tests.EMBEDDER
QUESTION = "Which Net Revenue definition applies to September 2026?"

# ── Pure rules ───────────────────────────────────────────────────────────────


def _c(name: str, **fields: object) -> Candidate:
    return Candidate("claim_version", uuid4(), name, **fields)  # type: ignore[arg-type]


def test_rrf_rewards_agreement_between_methods() -> None:
    """The worked example from Part 1: M is 2nd lexically and 1st semantically,
    N is 1st lexically only."""
    m, n, other = _c("M"), _c("N"), _c("O")
    fused = fuse([("lexical", [n, m]), ("semantic", [m, other])])
    assert [f.candidate.text for f in fused] == ["M", "N", "O"]
    assert fused[0].score == pytest.approx(1 / 62 + 1 / 61)
    assert fused[1].score == pytest.approx(1 / 61)
    assert fused[0].reasons == ("lexical rank 2", "semantic rank 1")


@pytest.mark.parametrize(
    ("fields", "group"),
    [
        ({"lifecycle_status": "active", "review_status": "approved"}, "governed"),
        ({"lifecycle_status": "active", "review_status": "not_required"}, "governed"),
        ({"lifecycle_status": "candidate", "review_status": "pending"}, "discussion"),
        ({"lifecycle_status": "superseded", "review_status": "approved"}, "history_or_conflict"),
        ({"lifecycle_status": "retracted", "review_status": "approved"}, "history_or_conflict"),
        ({"lifecycle_status": "active", "review_status": "disputed"}, "history_or_conflict"),
        (
            {
                "lifecycle_status": "candidate",
                "review_status": "pending",
                "epistemic_status": "disputed",
            },
            "history_or_conflict",
        ),
    ],
)
def test_groups_come_from_status(fields: dict[str, str], group: str) -> None:
    assert group_for(_c("x", **fields)) == group


def test_a_chunk_is_source_text() -> None:
    assert group_for(Candidate("source_chunk", uuid4(), "text")) == "source_text"


def test_code_builds_the_request_from_the_interpretation() -> None:
    reading = QueryInterpretation(
        intent="historical_audit",
        entities=[EntityMention(text="Net Revenue", entity_type="metric")],
        knowledge_types=["definition"],
        period_start=date(2026, 9, 1),
        period_end=date(2026, 10, 1),
        period_evidence="September 2026",
        as_known_at=date(2026, 9, 15),
        wants_official_only=True,
        sub_queries=[" Net Revenue definition "],
    )
    request = build_request("acme", QUESTION, FINANCE, reading, [])
    assert request.eligibility == "governed_only"
    assert request.searches == ("Net Revenue definition",)
    assert (request.valid_from, request.valid_to) == (date(2026, 9, 1), date(2026, 10, 1))
    assert request.known_at == datetime(2026, 9, 15, 23, 59, 59, 999999, tzinfo=UTC)


# ── Against the database ─────────────────────────────────────────────────────


def _trace_row(conn: Connection, trace_id: object) -> dict:
    row = conn.execute(
        text("SELECT * FROM memory.retrieval_traces WHERE id = :id"), {"id": trace_id}
    ).one()
    return dict(row._mapping)


def test_retrieve_groups_labels_and_traces_without_content(
    conn: Connection, world: dict[str, object]
) -> None:
    request = store_tests._request(
        question=QUESTION,
        searches=("Net Revenue refunded orders",),
        entity_ids=(world["entity"],),
    )
    result = retrieve(request, PostgresRetrievalStore(conn), EMBEDDER, FakeReranker(), "analyst-1")
    by_id = {item.item_id: item for item in result.items}

    groups = [item.group for item in result.items]
    assert groups == sorted(
        groups, key=["governed", "source_text", "discussion", "history_or_conflict"].index
    )
    assert by_id[world["finance"]].group == "governed"
    assert by_id[world["metric"]].group == "governed"
    assert by_id[world["candidate"]].group == "discussion"
    assert by_id[world["undated"]].validity_stated is False
    assert by_id[world["finance"]].validity_stated is True
    assert any(item.group == "source_text" for item in result.items)
    assert "as known now" in result.temporal_perspective
    # What the context package needs to name things (task 1.12).
    assert by_id[world["finance"]].version_number == 1
    assert by_id[world["metric"]].version_number == 2
    chunk = next(item for item in result.items if item.group == "source_text")
    assert chunk.version_number is None
    assert chunk.evidence[0].source_type == "document"
    assert chunk.evidence[0].external_source_id == "doc-f"  # Finance access: never doc-s
    assert [e.canonical_name for e in result.entities] == ["Net Revenue"]

    trace = _trace_row(conn, result.trace_id)
    stored = json.dumps({k: str(v) for k, v in trace.items()})
    assert QUESTION not in stored and "refunded" not in stored  # no content at all
    assert trace["status"] == "succeeded" and trace["requested_by"] == "analyst-1"
    assert trace["counts"]["rejected"]["scope"] == 1
    assert {s["item_id"] for s in trace["selected"]} == {str(i) for i in by_id}


def test_a_failed_retrieval_is_still_traced(conn: Connection, world: dict[str, object]) -> None:
    class BrokenReranker:
        model = "broken"

        def rerank(self, query: str, documents: object) -> None:
            raise RetrievalModelError("rerank service down")

    request = store_tests._request(question=QUESTION)
    with pytest.raises(RetrievalModelError):
        retrieve(request, PostgresRetrievalStore(conn), EMBEDDER, BrokenReranker(), "a")
    row = conn.execute(
        text("SELECT status, error FROM memory.retrieval_traces WHERE rerank_model = 'broken'")
    ).one()
    assert row.status == "failed" and "rerank service down" in row.error


def _model(reply: dict) -> StructuredGateway:
    spec = ModelSpec("fake", "fake-model", native_json_schema=True, accepts_temperature=False)
    return StructuredGateway(FakeProvider([json.dumps(reply)]), spec)


INTERPRETATION = {
    "intent": "definition_lookup",
    "entities": [
        {"text": "Net Revenue", "entity_type": "metric"},
        {"text": "Gross Margin", "entity_type": "metric"},
    ],
    "knowledge_types": [],
    "period_start": "2026-09-01",
    "period_end": "2026-10-01",
    "period_evidence": "September 2026",
    "as_known_at": None,
    "wants_official_only": False,
    "sub_queries": ["Net Revenue definition", "Net Revenue refunded orders"],
    "ambiguities": [],
}


def test_ask_goes_from_question_to_evidence(conn: Connection, world: dict[str, object]) -> None:
    result = ask(
        QUESTION,
        "acme",
        FINANCE,
        "analyst-1",
        _model(INTERPRETATION),
        PostgresRetrievalStore(conn),
        EMBEDDER,
        FakeReranker(),
    )
    ids = {item.item_id for item in result.items}
    assert world["finance"] in ids and world["sales"] not in ids
    assert any("Gross Margin" in gap for gap in result.coverage_gaps)
    assert "2026-09-01" in result.temporal_perspective
    trace = _trace_row(conn, result.trace_id)
    assert trace["interpreter_model"] == "fake-model"
    assert trace["settings"]["entity_ids"] == [str(world["entity"])]


def test_an_official_question_gets_no_unreviewed_discussion(
    conn: Connection, world: dict[str, object]
) -> None:
    reply = INTERPRETATION | {"wants_official_only": True}
    result = ask(
        QUESTION,
        "acme",
        FINANCE,
        "analyst-1",
        _model(reply),
        PostgresRetrievalStore(conn),
        EMBEDDER,
        FakeReranker(),
    )
    assert result.items and all(item.group != "discussion" for item in result.items)
