"""Search projections (task 1.10): chunking, text recipes and the indexer.

Database tests run inside a rolled-back transaction with the fake embedder.
"""

from itertools import pairwise
from uuid import uuid4

import pytest
from sqlalchemy import Connection, text
from test_memory_schema import _claim, _one, _source, _tenant, _version

from datadesk.llm.adapters.fake_retrieval import FakeEmbedder
from datadesk.memory.indexing import (
    ClaimRow,
    IndexingError,
    MetricRow,
    chunk_text,
    claim_searchable_text,
    index_tenant,
    metric_searchable_text,
)
from datadesk.persistence.index_store import PostgresIndexStore

# ── Chunking ─────────────────────────────────────────────────────────────────


def test_a_short_source_is_one_chunk_located_exactly() -> None:
    source = "  Net Revenue now excludes refunds.\n"
    [chunk] = chunk_text(source)
    assert (chunk.index, chunk.text) == (0, "Net Revenue now excludes refunds.")
    assert source[chunk.start : chunk.end] == chunk.text


def test_long_text_is_cut_into_overlapping_chunks_that_cover_every_word() -> None:
    source = " ".join(f"word{i}" for i in range(600))  # about 5,000 characters
    chunks = chunk_text(source, max_chars=1000, overlap_chars=150)
    assert len(chunks) > 1
    for chunk in chunks:
        assert source[chunk.start : chunk.end] == chunk.text
        assert len(chunk.text) <= 1000
    for before, after in pairwise(chunks):
        assert after.start < before.end  # they overlap
        assert after.start >= before.end - 150 - len("word599")  # by about the overlap
    covered = " ".join(c.text for c in chunks).split()
    assert set(covered) == set(source.split())
    assert chunks[-1].end == len(source)


def test_a_word_longer_than_a_chunk_still_moves_forward() -> None:
    source = "short " + "x" * 50 + " tail"
    chunks = chunk_text(source, max_chars=20, overlap_chars=5)
    assert [c.text for c in chunks] == ["short", "x" * 50, "tail"]


def test_blank_text_has_no_chunks() -> None:
    assert chunk_text(" \n\t ") == []


# ── Text recipes ─────────────────────────────────────────────────────────────


def test_claim_text_carries_the_official_name_value_and_qualifiers() -> None:
    row = ClaimRow(
        uuid4(),
        subject_name="Net Revenue",
        predicate="excludes",
        statement="NR now leaves out refunded orders.",  # uses an alias
        value="refunded order value",
        unit=None,
        qualifiers={"region": "south", "channel": "online"},
    )
    assert claim_searchable_text(row) == (
        "Net Revenue\nNR now leaves out refunded orders.\nexcludes: refunded order value\n"
        "channel: online\nregion: south"
    )


def test_metric_text_names_the_metric_and_version() -> None:
    row = MetricRow(
        uuid4(), "Net Revenue", "net_revenue", 2, "Delivered value minus refunds.", "order", "BRL"
    )
    text_ = metric_searchable_text(row)
    assert text_.startswith("Net Revenue (net_revenue), definition version 2\n")
    assert "grain: order" in text_ and "unit: BRL" in text_


# ── The indexer against Postgres ─────────────────────────────────────────────


def _content(conn: Connection, tenant: object, source: object, content: str) -> None:
    conn.execute(
        text(
            "INSERT INTO memory.source_contents (source_record_id, tenant_id, content) "
            "VALUES (:s, :t, :c)"
        ),
        {"s": source, "t": tenant, "c": content},
    )


def _metric(conn: Connection, tenant: object) -> object:
    metric = _one(
        conn,
        "INSERT INTO semantic.metrics (tenant_id, metric_key, canonical_name, description, owner) "
        "VALUES (:t, 'net_revenue', 'Net Revenue', 'Revenue after refunds', 'finance') "
        "RETURNING id",
        t=tenant,
    )
    return _one(
        conn,
        "INSERT INTO semantic.metric_versions (tenant_id, metric_id, version_number, description, "
        "calculation, grain, unit, created_by) VALUES (:t, :m, 1, "
        "'Delivered item value minus qualifying refunds', '{\"kind\": \"sum\"}', 'order', 'BRL', "
        "'test') RETURNING id",
        t=tenant,
        m=metric,
    )


@pytest.fixture
def world(conn: Connection) -> dict[str, object]:
    tenant = _tenant(conn, "acme")
    claim = _claim(conn, tenant)
    kept = _version(
        conn, tenant, claim, 1, "Active customers bought in 90 days", "(,)", "[2026-09-01,)"
    )
    deleted = _version(
        conn,
        tenant,
        claim,
        2,  # a second version of the same claim, deleted
        "Removed claim",
        "(,)",
        "[2026-09-01,)",
        "deleted",
        "rejected",
    )
    source = _source(conn, tenant, "msg-1")
    _content(conn, tenant, source, "Finance approved the refund rule for Net Revenue.")
    long_source = _source(conn, tenant, "doc-1")
    _content(conn, tenant, long_source, " ".join(f"paragraph{i} text" for i in range(400)))
    purged = _source(conn, tenant, "msg-2")
    _content(conn, tenant, purged, "Old salary details.")
    conn.execute(
        text("UPDATE memory.source_records SET retention_state = 'purged' WHERE id = :s"),
        {"s": purged},
    )
    metric_version = _metric(conn, tenant)
    return {
        "tenant": tenant,
        "kept": kept,
        "deleted": deleted,
        "source": source,
        "long": long_source,
        "purged": purged,
        "metric": metric_version,
    }


def _projected(conn: Connection, column: str, item: object) -> int:
    return int(
        _one(conn, f"SELECT count(*) FROM memory.search_projections WHERE {column} = :i", i=item)
    )


def test_index_writes_each_kind_once(conn: Connection, world: dict[str, object]) -> None:
    embedder = FakeEmbedder()
    report = index_tenant("acme", PostgresIndexStore(conn), embedder)

    assert (report.claim_versions, report.metric_versions, report.sources) == (1, 1, 2)
    assert _projected(conn, "claim_version_id", world["kept"]) == 1
    assert _projected(conn, "metric_version_id", world["metric"]) == 1
    assert _projected(conn, "source_record_id", world["source"]) == 1
    assert _projected(conn, "source_record_id", world["long"]) == report.chunks - 1 > 1
    assert _projected(conn, "claim_version_id", world["deleted"]) == 0  # deleted: never indexed
    assert _projected(conn, "source_record_id", world["purged"]) == 0  # purged: never copied
    assert all(kind == "document" for _, kind in embedder.calls)

    # A second run finds nothing pending and calls no provider.
    again = FakeEmbedder()
    assert index_tenant("acme", PostgresIndexStore(conn), again).claim_versions == 0
    assert again.calls == []


def test_indexed_text_is_found_by_keyword_and_by_meaning(
    conn: Connection, world: dict[str, object]
) -> None:
    embedder = FakeEmbedder()
    index_tenant("acme", PostgresIndexStore(conn), embedder)
    by_keyword = _one(
        conn,
        "SELECT coalesce(claim_version_id, metric_version_id, source_record_id) "
        "FROM memory.search_projections WHERE tenant_id = :t "
        "ORDER BY searchable_text <@> 'refund rule' LIMIT 1",
        t=world["tenant"],
    )
    assert by_keyword == world["source"]
    query = (
        "[" + ",".join(map(repr, embedder.embed(["customers bought"], "query").vectors[0])) + "]"
    )
    by_meaning = _one(
        conn,
        "SELECT coalesce(claim_version_id, metric_version_id, source_record_id) "
        "FROM memory.search_projections WHERE tenant_id = :t "
        "ORDER BY embedding <=> CAST(:q AS vector) LIMIT 1",
        t=world["tenant"],
        q=query,
    )
    assert by_meaning == world["kept"]


def test_unknown_tenant_is_an_error(conn: Connection) -> None:
    with pytest.raises(IndexingError, match="unknown tenant"):
        index_tenant("nobody", PostgresIndexStore(conn), FakeEmbedder())


def test_a_store_that_does_not_record_writes_cannot_loop_forever() -> None:
    row = ClaimRow(uuid4(), "X", "p", "s", "v", None, {})

    class ForgetfulStore:
        def pending_claims(self, *_: object) -> list[ClaimRow]:
            return [row]

        def pending_metrics(self, *_: object) -> list[MetricRow]:
            return []

        def pending_sources(self, *_: object) -> list:
            return []

        def write(self, *_: object) -> int:
            return 0

    with pytest.raises(IndexingError, match="not being indexed"):
        index_tenant("acme", ForgetfulStore(), FakeEmbedder())
