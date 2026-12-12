"""Memory schema tests: the rules the database itself must enforce (task 1.4).

Each test runs inside a transaction that is rolled back. Expected failures run
inside a savepoint (`begin_nested`), so the test can continue afterwards.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

from datadesk.db import create_db_engine

HASH = "a" * 64


@pytest.fixture
def conn() -> Iterator[Connection]:
    engine = create_db_engine()
    try:
        connection = engine.connect()
    except OperationalError:
        pytest.skip("Postgres unreachable — start it with `docker compose up -d`")
    transaction = connection.begin()
    yield connection
    transaction.rollback()
    connection.close()
    engine.dispose()


def _one(conn: Connection, sql: str, **params: object) -> object:
    return conn.execute(text(sql), params).scalar_one()


def _tenant(conn: Connection, slug: str) -> object:
    return _one(conn, "INSERT INTO tenants (slug, name) VALUES (:s, :s) RETURNING id", s=slug)


def _claim(conn: Connection, tenant: object) -> object:
    entity = _one(
        conn,
        "INSERT INTO memory.business_entities (tenant_id, entity_type, canonical_key, "
        "canonical_name) VALUES (:t, 'business_concept', 'active_customer', 'Active customer') "
        "RETURNING id",
        t=tenant,
    )
    return _one(
        conn,
        "INSERT INTO memory.memory_claims (tenant_id, knowledge_type, subject_entity_id, "
        "predicate, created_by) VALUES (:t, 'definition', :e, 'definition', 'test') RETURNING id",
        t=tenant,
        e=entity,
    )


def _version(
    conn: Connection,
    tenant: object,
    claim: object,
    number: int,
    statement: str,
    valid: str,
    recorded: str,
    lifecycle: str = "active",
    review: str = "approved",
) -> object:
    return _one(
        conn,
        "INSERT INTO memory.memory_claim_versions (tenant_id, claim_id, version_number, "
        "statement, object_value, epistemic_status, lifecycle_status, review_status, "
        "authority_kind, valid_period, recorded_period, created_by) "
        "VALUES (:t, :c, :n, :s, jsonb_build_object('value', CAST(:s AS text)), 'confirmed', "
        ":l, :r, 'authorized_owner', CAST(:valid AS daterange), CAST(:rec AS tstzrange), 'test') "
        "RETURNING id",
        t=tenant,
        c=claim,
        n=number,
        s=statement,
        l=lifecycle,
        r=review,
        valid=valid,
        rec=recorded,
    )


def _source(conn: Connection, tenant: object, external_id: str = "msg-1") -> object:
    return _one(
        conn,
        "INSERT INTO memory.source_records (tenant_id, source_type, external_source_id, "
        "content_hash, created_by) VALUES (:t, 'conversation_message', :x, :h, 'test') "
        "RETURNING id",
        t=tenant,
        x=external_id,
        h=HASH,
    )


def _believed(conn: Connection, claim: object, day: str, at: str) -> str:
    """What DataDesk believed, at moment `at`, was true on business date `day`."""
    return _one(
        conn,
        "SELECT statement FROM memory.memory_claim_versions WHERE claim_id = :c "
        "AND lifecycle_status IN ('active', 'superseded') "
        "AND valid_period @> CAST(:day AS date) AND recorded_period @> CAST(:at AS timestamptz)",
        c=claim,
        day=day,
        at=at,
    )


def test_correction_keeps_both_timelines(conn: Connection) -> None:
    """The blueprint's scenario (L3149-3171), with the three rows it needs."""
    tenant = _tenant(conn, "acme")
    claim = _claim(conn, tenant)
    first = _version(conn, tenant, claim, 1, "old", "(,)", "[2026-09-01,)")

    # October 12: DataDesk learns the definition changed on October 1.
    conn.execute(
        text(
            "UPDATE memory.memory_claim_versions SET lifecycle_status = 'superseded', "
            "recorded_period = tstzrange(lower(recorded_period), '2026-10-12', '[)') "
            "WHERE id = :id"
        ),
        {"id": first},
    )
    _version(conn, tenant, claim, 2, "old", "(,2026-10-01)", "[2026-10-12,)", "superseded")
    _version(conn, tenant, claim, 3, "new", "[2026-10-01,)", "[2026-10-12,)")

    today = "2026-12-13"
    assert _believed(conn, claim, "2026-10-05", today) == "new"
    assert _believed(conn, claim, "2026-09-15", today) == "old"
    assert _believed(conn, claim, "2026-10-05", "2026-10-05") == "old"


def test_two_in_force_versions_cannot_overlap(conn: Connection) -> None:
    tenant = _tenant(conn, "acme")
    claim = _claim(conn, tenant)
    _version(conn, tenant, claim, 1, "old", "(,)", "[2026-09-01,)")
    with pytest.raises(IntegrityError, match="exclusion"), conn.begin_nested():
        _version(conn, tenant, claim, 2, "new", "[2026-10-01,)", "[2026-10-12,)")
    # A pending proposal may overlap: it is not yet in force.
    _version(
        conn, tenant, claim, 2, "new", "[2026-10-01,)", "[2026-10-12,)", "candidate", "pending"
    )


def test_version_content_is_append_only(conn: Connection) -> None:
    tenant = _tenant(conn, "acme")
    version = _version(conn, tenant, _claim(conn, tenant), 1, "old", "(,)", "[2026-09-01,)")

    def update(assignment: str) -> None:
        conn.execute(
            text(f"UPDATE memory.memory_claim_versions SET {assignment} WHERE id = :id"),
            {"id": version},
        )

    with pytest.raises(IntegrityError, match="append-only"), conn.begin_nested():
        update("statement = 'edited'")
    with pytest.raises(IntegrityError, match="closed once"), conn.begin_nested():
        update("recorded_period = '[2026-08-01,2026-10-12)'")  # start moved
    update("review_status = 'disputed'")
    update("recorded_period = '[2026-09-01,2026-10-12)'")
    with pytest.raises(IntegrityError, match="closed once"), conn.begin_nested():
        update("recorded_period = '[2026-09-01,2026-10-20)'")  # closed again


def test_links_cannot_cross_tenants(conn: Connection) -> None:
    acme, other = _tenant(conn, "acme"), _tenant(conn, "other")
    version = _version(conn, acme, _claim(conn, acme), 1, "old", "(,)", "[2026-09-01,)")
    foreign_source = _source(conn, other)
    with pytest.raises(IntegrityError, match="foreign key"), conn.begin_nested():
        conn.execute(
            text(
                "INSERT INTO memory.claim_evidence (tenant_id, claim_version_id, "
                "source_record_id, evidence_role, created_by) "
                "VALUES (:t, :v, :s, 'supports', 'test')"
            ),
            {"t": acme, "v": version, "s": foreign_source},
        )


def test_status_rules(conn: Connection) -> None:
    tenant = _tenant(conn, "acme")
    claim = _claim(conn, tenant)
    with pytest.raises(IntegrityError, match="check"), conn.begin_nested():
        _version(conn, tenant, claim, 1, "x", "(,)", "[2026-09-01,)", "active", "pending")
    with pytest.raises(IntegrityError, match="check"), conn.begin_nested():
        _version(conn, tenant, claim, 1, "x", "(,)", "[2026-09-01,)", "approved", "approved")
    # The blueprint's example: inferred, awaiting review (L20628-20638).
    _version(conn, tenant, claim, 1, "x", "(,)", "[2026-09-01,)", "candidate", "pending")


def test_status_changes_are_audited(conn: Connection) -> None:
    conn.execute(text("SET LOCAL datadesk.actor = 'alice'"))
    tenant = _tenant(conn, "acme")
    version = _version(conn, tenant, _claim(conn, tenant), 1, "x", "(,)", "[2026-09-01,)")
    conn.execute(
        text("UPDATE memory.memory_claim_versions SET review_status = 'disputed' WHERE id = :id"),
        {"id": version},
    )
    events = conn.execute(
        text(
            "SELECT event_type, actor, details FROM audit_events WHERE target_id = :id ORDER BY id"
        ),
        {"id": version},
    ).all()
    assert [e.event_type for e in events] == [
        "memory_claim_versions.insert",
        "memory_claim_versions.update",
    ]
    assert {e.actor for e in events} == {"alice"}
    assert events[1].details["from"]["review_status"] == "approved"
    assert events[1].details["to"]["review_status"] == "disputed"
    with pytest.raises(IntegrityError, match="append-only"), conn.begin_nested():
        conn.execute(text("UPDATE audit_events SET actor = 'mallory'"))


def test_metric_registry_rules(conn: Connection) -> None:
    tenant = _tenant(conn, "acme")
    metric = _one(
        conn,
        "INSERT INTO semantic.metrics (tenant_id, metric_key, canonical_name, description, "
        "owner) VALUES (:t, 'delivered_item_sales', 'Delivered Item Sales', "
        "'Item prices of delivered orders', 'finance') RETURNING id",
        t=tenant,
    )

    def version(number: int, review: str, approver: str | None, valid: str) -> None:
        conn.execute(
            text(
                "INSERT INTO semantic.metric_versions (tenant_id, metric_id, version_number, "
                "description, calculation, grain, unit, currency, valid_period, "
                "lifecycle_status, review_status, approved_by, approved_at, created_by) "
                "VALUES (:t, :m, :n, 'sum of item price', "
                '\'{"kind": "sql_expression", "expression": "sum(price)"}\', '
                "'order_item', 'currency', 'BRL', CAST(:valid AS daterange), 'active', :r, "
                "CAST(:a AS text), CASE WHEN CAST(:a AS text) IS NULL THEN NULL ELSE now() END, "
                "'test')"
            ),
            {"t": tenant, "m": metric, "n": number, "r": review, "a": approver, "valid": valid},
        )

    with pytest.raises(IntegrityError, match="check"), conn.begin_nested():
        version(1, "approved", None, "(,)")  # approved needs an approver
    with pytest.raises(IntegrityError, match="check"), conn.begin_nested():
        version(1, "pending", None, "(,)")  # active needs approval
    version(1, "approved", "finance-director", "(,2026-10-01)")
    with pytest.raises(IntegrityError, match="exclusion"), conn.begin_nested():
        version(2, "approved", "finance-director", "[2026-09-01,)")  # overlaps v1
    version(2, "approved", "finance-director", "[2026-10-01,)")


def test_search_projection_rules(conn: Connection) -> None:
    tenant = _tenant(conn, "acme")
    version = _version(conn, tenant, _claim(conn, tenant), 1, "x", "(,)", "[2026-09-01,)")
    source = _source(conn, tenant)
    insert = (
        "INSERT INTO memory.search_projections (tenant_id, claim_version_id, source_record_id, "
        "representation_version, searchable_text, embedding, embedding_model) "
        "VALUES (:t, :v, :s, 'claim-text-v1', :text, CAST(:e AS vector), :model)"
    )
    with pytest.raises(IntegrityError, match="check"), conn.begin_nested():
        conn.execute(  # two targets at once
            text(insert),
            {"t": tenant, "v": version, "s": source, "text": "x", "e": None, "model": None},
        )
    with pytest.raises(DBAPIError, match="1024"), conn.begin_nested():
        conn.execute(
            text(insert),
            {"t": tenant, "v": version, "s": None, "text": "x", "e": "[1,2,3]", "model": "m"},
        )
    for target, words in ((version, "enterprise renewal window"), (source, "office policy")):
        is_claim = target == version
        conn.execute(
            text(insert),
            {
                "t": tenant,
                "v": target if is_claim else None,
                "s": None if is_claim else target,
                "text": words,
                "e": "[" + ",".join(["0.1"] * 1024) + "]",
                "model": "voyage-4",
            },
        )
    best = _one(
        conn,
        "SELECT searchable_text FROM memory.search_projections "
        "ORDER BY searchable_text <@> 'renewal window' LIMIT 1",
    )
    assert best == "enterprise renewal window"


def test_ingestion_and_evidence_are_idempotent(conn: Connection) -> None:
    tenant = _tenant(conn, "acme")
    source = _source(conn, tenant)
    run = (
        "INSERT INTO memory.ingestion_runs (tenant_id, source_record_id, idempotency_key, "
        "extractor_kind, extractor_model, extractor_version, prompt_version, schema_version) "
        "VALUES (:t, :s, 'msg-1:v1', 'llm', :model, 'v1', 'p1', 's1')"
    )
    with pytest.raises(IntegrityError, match="check"), conn.begin_nested():
        conn.execute(text(run), {"t": tenant, "s": source, "model": None})  # llm without model
    conn.execute(text(run), {"t": tenant, "s": source, "model": "claude-opus-5-5"})
    with pytest.raises(IntegrityError, match="unique"), conn.begin_nested():
        conn.execute(text(run), {"t": tenant, "s": source, "model": "claude-opus-5-5"})

    version = _version(conn, tenant, _claim(conn, tenant), 1, "x", "(,)", "[2026-09-01,)")
    evidence = (
        "INSERT INTO memory.claim_evidence (tenant_id, claim_version_id, source_record_id, "
        "evidence_role, created_by) VALUES (:t, :v, :s, 'supports', 'test')"
    )
    conn.execute(text(evidence), {"t": tenant, "v": version, "s": source})
    with pytest.raises(IntegrityError, match="unique"), conn.begin_nested():
        conn.execute(text(evidence), {"t": tenant, "v": version, "s": source})
    with pytest.raises(IntegrityError, match="append-only"), conn.begin_nested():
        conn.execute(text("UPDATE memory.claim_evidence SET evidence_role = 'refutes'"))
    with pytest.raises(IntegrityError, match="check"), conn.begin_nested():
        conn.execute(
            text(
                "INSERT INTO memory.memory_relations (tenant_id, source_version_id, "
                "target_version_id, relation_type, created_by) "
                "VALUES (:t, :v, :v, 'supports', 'test')"
            ),
            {"t": tenant, "v": version},
        )
