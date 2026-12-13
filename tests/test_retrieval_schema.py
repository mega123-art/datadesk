"""Schema rules added for retrieval (task 1.10): source chunks and retrieval traces.

Runs inside a rolled-back transaction, like the task 1.4 schema tests it reuses.
"""

import json

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError
from test_memory_schema import _claim, _one, _source, _tenant, _version

CHUNK = (
    "INSERT INTO memory.search_projections (tenant_id, claim_version_id, source_record_id, "
    "representation_version, searchable_text, chunk_index, chunk_start, chunk_end) "
    "VALUES (:t, :v, :s, 'chunk-v1', :text, :i, :a, :b) RETURNING id"
)


def _chunk(conn: Connection, **params: object) -> object:
    values = {"v": None, "s": None, "text": "some text", "i": None, "a": None, "b": None}
    return conn.execute(text(CHUNK), values | params).scalar_one()


def test_a_source_has_many_located_chunks(conn: Connection) -> None:
    tenant = _tenant(conn, "acme")
    source = _source(conn, tenant)
    _chunk(conn, t=tenant, s=source, text="first part", i=0, a=0, b=1600)
    _chunk(conn, t=tenant, s=source, text="second part", i=1, a=1400, b=3000)  # overlaps
    with pytest.raises(IntegrityError, match="one_current"), conn.begin_nested():
        _chunk(conn, t=tenant, s=source, text="again", i=1, a=1400, b=3000)


def test_chunk_columns_belong_to_sources_only(conn: Connection) -> None:
    tenant = _tenant(conn, "acme")
    version = _version(conn, tenant, _claim(conn, tenant), 1, "x", "(,)", "[2026-09-01,)")
    source = _source(conn, tenant)
    with pytest.raises(IntegrityError, match="chunk_only_for_sources"), conn.begin_nested():
        _chunk(conn, t=tenant, v=version, i=0, a=0, b=1)  # a claim has no chunks
    with pytest.raises(IntegrityError, match="chunk_only_for_sources"), conn.begin_nested():
        _chunk(conn, t=tenant, s=source)  # a source must say which chunk
    with pytest.raises(IntegrityError, match="chunk_location"), conn.begin_nested():
        _chunk(conn, t=tenant, s=source, i=0, a=10, b=10)  # empty range
    with pytest.raises(IntegrityError, match="chunk_location"), conn.begin_nested():
        _chunk(conn, t=tenant, s=source, i=0, a=0, b=None)  # half a location


def test_chunk_text_and_location_never_change(conn: Connection) -> None:
    tenant = _tenant(conn, "acme")
    chunk = _chunk(conn, t=tenant, s=_source(conn, tenant), i=0, a=0, b=9)
    for change in ("searchable_text = 'edited'", "chunk_end = 20"):
        with pytest.raises(IntegrityError, match="append-only"), conn.begin_nested():
            conn.execute(
                text(f"UPDATE memory.search_projections SET {change} WHERE id = :id"), {"id": chunk}
            )
    # Marking a projection stale is still allowed (freshness, 7.12 §12).
    conn.execute(
        text("UPDATE memory.search_projections SET projection_state = 'stale' WHERE id = :id"),
        {"id": chunk},
    )


TRACE = (
    "INSERT INTO memory.retrieval_traces (tenant_id, requested_by, question_hash, "
    "retrieval_version, settings, counts, selected, status, error) "
    "VALUES (:t, 'test', :h, 'retrieval-v1', CAST(:s AS jsonb), CAST(:c AS jsonb), "
    "CAST(:sel AS jsonb), :status, :error) RETURNING id"
)


def _trace(conn: Connection, tenant: object, **changes: object) -> object:
    params = {
        "t": tenant,
        "h": "b" * 64,
        "s": json.dumps({"valid_from": "2026-09-01", "eligibility": "include_candidates"}),
        "c": json.dumps({"lexical": 12, "semantic": 50, "rejected": {"wrong_scope": 3}}),
        "sel": json.dumps([{"item_id": "x", "group": "governed", "reasons": ["lexical rank 1"]}]),
        "status": "succeeded",
        "error": None,
    }
    return conn.execute(text(TRACE), params | changes).scalar_one()


def test_trace_rules(conn: Connection) -> None:
    tenant = _tenant(conn, "acme")
    trace = _trace(conn, tenant)
    with pytest.raises(IntegrityError, match="question_hash"), conn.begin_nested():
        _trace(conn, tenant, h="Which Net Revenue definition?")  # text, not a hash
    with pytest.raises(IntegrityError, match="check"), conn.begin_nested():
        _trace(conn, tenant, status="failed")  # a failure must say why
    with pytest.raises(IntegrityError, match="check"), conn.begin_nested():
        _trace(conn, tenant, sel=json.dumps({"not": "a list"}))
    with pytest.raises(IntegrityError, match="append-only"), conn.begin_nested():
        conn.execute(
            text(
                "UPDATE memory.retrieval_traces SET status = 'failed', error = 'x' WHERE id = :id"
            ),
            {"id": trace},
        )
    # Retention may delete a trace.
    conn.execute(text("DELETE FROM memory.retrieval_traces WHERE id = :id"), {"id": trace})
    assert (
        _one(conn, "SELECT count(*) FROM memory.retrieval_traces WHERE tenant_id = :t", t=tenant)
        == 0
    )
