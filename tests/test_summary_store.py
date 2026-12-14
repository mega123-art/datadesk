"""Summary storage (task 1.12; 7.12 §10.1): provenance computed from the database,
reuse by fingerprint, tenant isolation, never edited, deleted with a purged source.

Uses the retrieval world (rolled back): Finance and Sales claims, a confidential claim,
indexed Finance and Sales documents, and a second tenant.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
import test_retrieval_store as store_tests
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from datadesk.memory.summaries import SummaryError
from datadesk.memory.summary_contracts import MemorySummary, SourceItem, SummaryStatement
from datadesk.persistence.summary_store import PostgresSummaryStore

world = store_tests.world


def _chunk_id(conn: Connection, source: object) -> UUID:
    return conn.execute(  # type: ignore[no-any-return]
        text("SELECT id FROM memory.search_projections WHERE source_record_id = :s LIMIT 1"),
        {"s": source},
    ).scalar_one()


def _summary(*items: SourceItem, fp: str = "a" * 64) -> MemorySummary:
    return MemorySummary(
        summary_id=uuid4(),
        statements=(
            SummaryStatement(text="An analyst proposed v3.", stance="proposal", sources=[1]),
        ),
        source_items=items,
        fingerprint=fp,
        generated_at=datetime(2026, 12, 15, tzinfo=UTC),
        summary_version="summarize-v1",
        model="fake-model",
        coverage_notes=(),
    )


def test_provenance_is_computed_from_the_database(conn: Connection, world: dict) -> None:
    store = PostgresSummaryStore(conn)
    chunk = _chunk_id(conn, world["finance_doc"])
    conn.execute(
        text(
            "INSERT INTO memory.claim_evidence (tenant_id, claim_version_id, source_record_id, "
            "evidence_role, created_by) VALUES (:t, :v, :s, 'supports', 'test')"
        ),
        {"t": world["tenant"], "v": world["candidate"], "s": world["sales_doc"]},
    )
    saved = store.save(
        "acme",
        _summary(
            SourceItem("claim_version", world["candidate"]),
            SourceItem("source_chunk", chunk),
            SourceItem("claim_version", world["secret"]),
        ),
    )
    assert saved.required_scopes == ("workspace:finance",)
    assert saved.max_sensitivity == "confidential"  # the highest of its sources
    stored_sources = conn.execute(
        text("SELECT source_record_ids FROM memory.memory_summaries WHERE id = :id"),
        {"id": saved.summary_id},
    ).scalar_one()
    assert set(stored_sources) == {world["finance_doc"], world["sales_doc"]}  # chunk + evidence
    assert store.find("acme", saved.fingerprint) == saved


def test_the_same_fingerprint_is_stored_once(conn: Connection, world: dict) -> None:
    store = PostgresSummaryStore(conn)
    first = store.save("acme", _summary(SourceItem("claim_version", world["candidate"])))
    again = store.save("acme", _summary(SourceItem("claim_version", world["candidate"])))
    assert again.summary_id == first.summary_id
    assert store.find("acme", "b" * 64) is None


def test_another_tenants_item_is_refused(conn: Connection, world: dict) -> None:
    store = PostgresSummaryStore(conn)
    with pytest.raises(SummaryError, match="not this tenant's"):
        store.save("other", _summary(SourceItem("claim_version", world["candidate"])))
    with pytest.raises(SummaryError, match="at least one item"):
        store.save("acme", _summary())
    assert store.find("other", "a" * 64) is None


def test_a_summary_is_never_edited(conn: Connection, world: dict) -> None:
    saved = PostgresSummaryStore(conn).save(
        "acme", _summary(SourceItem("claim_version", world["candidate"]))
    )
    with pytest.raises(DBAPIError), conn.begin_nested():
        conn.execute(
            text("UPDATE memory.memory_summaries SET model = 'x' WHERE id = :id"),
            {"id": saved.summary_id},
        )


def test_purging_a_source_deletes_the_summaries_holding_its_words(
    conn: Connection, world: dict
) -> None:
    store = PostgresSummaryStore(conn)
    finance = store.save(
        "acme", _summary(SourceItem("source_chunk", _chunk_id(conn, world["finance_doc"])))
    )
    sales = store.save(
        "acme",
        _summary(SourceItem("source_chunk", _chunk_id(conn, world["sales_doc"])), fp="c" * 64),
    )
    assert store.delete_for_source("acme", world["finance_doc"]) == 1
    assert store.find("acme", finance.fingerprint) is None
    assert store.find("acme", sales.fingerprint) == sales
