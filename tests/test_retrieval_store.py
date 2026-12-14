"""The three search methods and their hard filters (task 1.10, 7.12 §3, §5, §6).

One world, rolled back after each test: Finance and Sales workspaces, a confidential
claim, a candidate, a deleted version, a corrected (closed) claim, an undated claim,
the metric registry, source chunks, and a second tenant using the same words.
Every search runs with the fake embedder.
"""

from datetime import UTC, date, datetime
from uuid import UUID

import pytest
from sqlalchemy import Connection, text
from test_memory_schema import _one, _tenant

from datadesk.llm.adapters.fake_retrieval import FakeEmbedder
from datadesk.memory.indexing import index_tenant
from datadesk.memory.retrieval import RetrievalError
from datadesk.memory.retrieval_contracts import AccessScope, RetrievalRequest
from datadesk.persistence.index_store import PostgresIndexStore
from datadesk.persistence.retrieval_store import PostgresRetrievalStore

FINANCE = AccessScope(frozenset({("tenant", None), ("workspace", "finance")}))
EMBEDDER = FakeEmbedder()
MODEL = EMBEDDER.model


def _entity(conn: Connection, tenant: object) -> object:
    return _one(
        conn,
        "INSERT INTO memory.business_entities (tenant_id, entity_type, canonical_key, "
        "canonical_name) VALUES (:t, 'metric', 'net_revenue', 'Net Revenue') RETURNING id",
        t=tenant,
    )


def _claim(
    conn: Connection,
    tenant: object,
    entity: object,
    statement: str,
    scope: tuple[str, str | None] = ("workspace", "finance"),
    sensitivity: str = "ordinary",
    lifecycle: str = "active",
    review: str = "approved",
    valid: str = "[2026-07-01,2026-10-01)",
    recorded: str = "[2026-07-03,)",
    kind: str = "definition",
) -> UUID:
    claim = _one(
        conn,
        "INSERT INTO memory.memory_claims (tenant_id, knowledge_type, subject_entity_id, "
        "predicate, scope_type, scope_id, sensitivity, created_by) VALUES (:t, :kind, "
        ":e, 'definition', :st, :sid, :sens, 'test') RETURNING id",
        t=tenant,
        e=entity,
        st=scope[0],
        sid=scope[1],
        sens=sensitivity,
        kind=kind,
    )
    return _one(  # type: ignore[return-value]
        conn,
        "INSERT INTO memory.memory_claim_versions (tenant_id, claim_id, version_number, "
        "statement, object_value, epistemic_status, lifecycle_status, review_status, "
        "authority_kind, valid_period, recorded_period, created_by) VALUES (:t, :c, 1, :s, "
        "'{\"value\": \"x\"}', 'observed', :l, :r, 'user_statement', CAST(:v AS daterange), "
        "CAST(:rec AS tstzrange), 'test') RETURNING id",
        t=tenant,
        c=claim,
        s=statement,
        l=lifecycle,
        r=review,
        v=valid,
        rec=recorded,
    )


def _source(conn: Connection, tenant: object, ext: str, scope_id: str, content: str) -> UUID:
    source = _one(
        conn,
        "INSERT INTO memory.source_records (tenant_id, source_type, external_source_id, "
        "content_hash, created_by, scope_type, scope_id, captured_at) VALUES (:t, 'document', "
        ":x, :h, 'test', 'workspace', :sid, '2026-07-02') RETURNING id",
        t=tenant,
        x=ext,
        h="c" * 64,
        sid=scope_id,
    )
    conn.execute(
        text(
            "INSERT INTO memory.source_contents (source_record_id, tenant_id, content) "
            "VALUES (:s, :t, :c)"
        ),
        {"s": source, "t": tenant, "c": content},
    )
    return source  # type: ignore[return-value]


@pytest.fixture
def world(conn: Connection) -> dict[str, object]:
    tenant = _tenant(conn, "acme")
    entity = _entity(conn, tenant)
    w: dict[str, object] = {"tenant": tenant, "entity": entity}
    w["finance"] = _claim(conn, tenant, entity, "Net Revenue excludes refunded orders")
    w["sales"] = _claim(
        conn,
        tenant,
        entity,
        "Net Revenue refunded refunded refunded orders count",
        scope=("workspace", "sales"),
    )
    w["secret"] = _claim(
        conn, tenant, entity, "Net Revenue refunded payroll adjustment", sensitivity="confidential"
    )
    w["candidate"] = _claim(
        conn,
        tenant,
        entity,
        "We use Net Revenue v3 with refunded orders now",
        lifecycle="candidate",
        review="pending",
    )
    w["deleted"] = _claim(
        conn,
        tenant,
        entity,
        "Net Revenue refunded deleted text",
        lifecycle="deleted",
        review="rejected",
    )
    w["corrected"] = _claim(
        conn,
        tenant,
        entity,
        "Net Revenue old refunded orders rule",
        recorded="[2026-07-03,2026-11-10)",
    )
    w["undated"] = _claim(conn, tenant, entity, "Net Revenue refunded orders in BRL", valid="(,)")
    metric = _one(
        conn,
        "INSERT INTO semantic.metrics (tenant_id, metric_key, canonical_name, "
        "description, owner) VALUES (:t, 'net_revenue', 'Net Revenue', 'd', 'finance') "
        "RETURNING id",
        t=tenant,
    )
    w["metric"] = _one(
        conn,
        "INSERT INTO semantic.metric_versions (tenant_id, metric_id, version_number, description, "
        "calculation, grain, unit, lifecycle_status, review_status, approved_by, approved_at, "
        "valid_period, recorded_period, created_by) VALUES (:t, :m, 2, 'Delivered value minus "
        "refunded orders', '{\"kind\": \"sum\"}', 'order', 'BRL', 'active', 'approved', "
        "'finance-controller', '2026-07-03', '[2026-07-01,2026-10-01)', '[2026-07-03,)', 'test') "
        "RETURNING id",
        t=tenant,
        m=metric,
    )
    w["finance_doc"] = _source(
        conn, tenant, "doc-f", "finance", "Finance decision: refunded orders leave Net Revenue."
    )
    w["sales_doc"] = _source(conn, tenant, "doc-s", "sales", "Sales: refunded orders stay in.")
    other = _tenant(conn, "other")
    _claim(
        conn,
        other,
        _entity(conn, other),
        "Net Revenue refunded orders other tenant",
        scope=("workspace", "finance"),
    )
    for slug in ("acme", "other"):
        index_tenant(slug, PostgresIndexStore(conn), EMBEDDER)
    return w


def _request(**changes: object) -> RetrievalRequest:
    base: dict[str, object] = {
        "tenant": "acme",
        "question": "q",
        "access": FINANCE,
        "searches": ("refunded orders",),
    }
    return RetrievalRequest(**(base | changes))  # type: ignore[arg-type]


def _vector(words: str) -> tuple[float, ...]:
    return EMBEDDER.embed([words], "query").vectors[0]


def _ids(candidates: list) -> set[object]:
    return {c.item_id for c in candidates}


def _search_all(store: PostgresRetrievalStore, request: RetrievalRequest) -> set[object]:
    found = _ids(store.lexical(request, "Net Revenue refunded orders", MODEL, 50))
    found |= _ids(store.semantic(request, _vector("Net Revenue refunded orders"), MODEL, 50))
    return found | _ids(store.structured(request, 50))


def test_finance_never_sees_sales_confidential_deleted_or_another_tenant(
    conn: Connection, world: dict[str, object]
) -> None:
    store = PostgresRetrievalStore(conn)
    found = _search_all(store, _request(entity_ids=(world["entity"],)))
    assert {world["finance"], world["candidate"], world["undated"], world["metric"]} <= found
    for hidden in ("sales", "secret", "deleted"):
        assert world[hidden] not in found, hidden
    texts = {c.text for c in store.lexical(_request(), "other tenant", MODEL, 50)}
    assert not any("other tenant" in t for t in texts)


def test_filters_run_before_ranking(conn: Connection, world: dict[str, object]) -> None:
    """Sales repeats the words three times and would rank first; Finance must still
    get a full answer, not an empty top 1 (§5.1)."""
    store = PostgresRetrievalStore(conn)
    everyone = _request(
        access=AccessScope(
            frozenset({("tenant", None), ("workspace", "finance"), ("workspace", "sales")})
        )
    )
    assert store.lexical(everyone, "refunded", MODEL, 1)[0].item_id == world["sales"]
    [best] = store.lexical(_request(), "refunded", MODEL, 1)
    assert best.item_id != world["sales"]


def test_higher_clearance_sees_confidential(conn: Connection, world: dict[str, object]) -> None:
    cleared = AccessScope(FINANCE.scopes, max_sensitivity="confidential")
    found = _ids(
        PostgresRetrievalStore(conn).lexical(_request(access=cleared), "payroll", MODEL, 50)
    )
    assert world["secret"] in found


def test_governed_only_drops_candidates(conn: Connection, world: dict[str, object]) -> None:
    store = PostgresRetrievalStore(conn)
    found = _search_all(store, _request(entity_ids=(world["entity"],), eligibility="governed_only"))
    assert world["candidate"] not in found
    assert world["finance"] in found


def test_period_filter_keeps_undated_claims(conn: Connection, world: dict[str, object]) -> None:
    store = PostgresRetrievalStore(conn)
    november = _request(
        entity_ids=(world["entity"],), valid_from=date(2026, 11, 1), valid_to=date(2026, 12, 1)
    )
    found = _ids(store.structured(november, 50))
    assert world["finance"] not in found  # valid July to September only
    assert world["undated"] in found  # no stated period: kept, labelled later


def test_known_at_answers_what_we_knew_then(conn: Connection, world: dict[str, object]) -> None:
    store = PostgresRetrievalStore(conn)
    then = _ids(
        store.structured(
            _request(entity_ids=(world["entity"],), known_at=datetime(2026, 9, 15, tzinfo=UTC)), 50
        )
    )
    now = _ids(store.structured(_request(entity_ids=(world["entity"],)), 50))
    before = _ids(
        store.structured(
            _request(entity_ids=(world["entity"],), known_at=datetime(2026, 6, 1, tzinfo=UTC)), 50
        )
    )
    assert world["corrected"] in then and world["corrected"] not in now
    assert before == set()  # nothing was recorded before July 3


def test_structured_ranks_dated_first_and_finds_unindexed(
    conn: Connection, world: dict[str, object]
) -> None:
    store = PostgresRetrievalStore(conn)
    late = _claim(conn, world["tenant"], world["entity"], "Added after indexing")
    request = _request(entity_ids=(world["entity"],))
    ranked = [c.item_id for c in store.structured(request, 50)]
    assert late in ranked  # found from the main tables, though not indexed
    assert ranked.index(world["undated"]) == len(ranked) - 1
    assert store.unindexed(request, MODEL) == 1
    metric = next(c for c in store.structured(request, 50) if c.item_id == world["metric"])
    assert (metric.authority_kind, metric.approved_by) == ("metric_registry", "finance-controller")


def test_registry_needs_tenant_wide_access(conn: Connection, world: dict[str, object]) -> None:
    workspace_only = AccessScope(frozenset({("workspace", "finance")}))
    found = _search_all(
        PostgresRetrievalStore(conn), _request(access=workspace_only, entity_ids=(world["entity"],))
    )
    assert world["metric"] not in found and world["finance"] in found


def test_chunks_follow_their_source_access(conn: Connection, world: dict[str, object]) -> None:
    hits = PostgresRetrievalStore(conn).lexical(_request(), "refunded orders", MODEL, 50)
    sources = {c.source_record_id for c in hits if c.item_type == "source_chunk"}
    assert sources == {world["finance_doc"]}
    chunk = next(c for c in hits if c.item_type == "source_chunk")
    assert (chunk.chunk_start, chunk.chunk_end) == (0, len(chunk.text))


def test_evidence_is_rechecked_against_the_source(
    conn: Connection, world: dict[str, object]
) -> None:
    for source, role in ((world["finance_doc"], "supports"), (world["sales_doc"], "refutes")):
        conn.execute(
            text(
                "INSERT INTO memory.claim_evidence (tenant_id, claim_version_id, "
                "source_record_id, evidence_role, locator, excerpt, created_by) "
                "VALUES (:t, :v, :s, :r, 'chars:0-10', 'excerpt', 'test')"
            ),
            {"t": world["tenant"], "v": world["finance"], "s": source, "r": role},
        )
    refs, withheld = PostgresRetrievalStore(conn).evidence(_request(), [world["finance"]])[
        world["finance"]
    ]
    assert [(r.source_record_id, r.role) for r in refs] == [(world["finance_doc"], "supports")]
    assert withheld == 1  # the Sales source's refutation exists but is not shown
    assert (refs[0].source_type, refs[0].external_source_id) == ("document", "doc-f")


def test_entity_names_keep_the_order_asked_and_stay_in_the_tenant(
    conn: Connection, world: dict[str, object]
) -> None:
    store = PostgresRetrievalStore(conn)
    names = store.entity_names("acme", [world["entity"]])
    assert [(n.entity_id, n.entity_type, n.canonical_name) for n in names] == [
        (world["entity"], "metric", "Net Revenue")
    ]
    assert store.entity_names("other", [world["entity"]]) == []  # another tenant's id
    assert store.entity_names("acme", []) == []


def test_rejections_are_counted_for_the_trace(conn: Connection, world: dict[str, object]) -> None:
    counts = PostgresRetrievalStore(conn).rejections(_request(entity_ids=(world["entity"],)))
    assert counts["scope"] == 1 and counts["sensitivity"] == 1 and counts["lifecycle"] == 1
    assert counts["not_recorded_then"] == 1  # the corrected claim


def test_unknown_tenant(conn: Connection) -> None:
    with pytest.raises(RetrievalError, match="unknown tenant"):
        PostgresRetrievalStore(conn).lexical(_request(tenant="nobody"), "x", MODEL, 5)
