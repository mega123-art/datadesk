"""Memory ingestion tests (task 1.6): fake model, real database, rolled back afterwards."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import OperationalError

from datadesk.db import create_db_engine
from datadesk.llm.adapters.fake import FakeProvider
from datadesk.llm.capabilities import model_spec
from datadesk.llm.structured import StructuredGateway
from datadesk.memory.contracts import (
    ClaimExtraction,
    SourceClassification,
    check_claim_extraction,
)
from datadesk.memory.ingestion import (
    IngestionError,
    SourceInput,
    admit,
    canonical_key,
    ingest,
)
from datadesk.persistence.memory_store import PostgresMemoryStore, create_tenant

# The blueprint's own example message (L4691-4693).
MESSAGE = (
    "Starting October 1, active customers must have completed at least one paid "
    "transaction. Trial users should no longer count."
)
SPEC = model_spec("anthropic", "claude-opus-5-5")


@pytest.fixture
def conn() -> Iterator[Connection]:
    engine = create_db_engine()
    try:
        connection = engine.connect()
    except OperationalError:
        pytest.skip("Postgres unreachable — start it with `docker compose up -d`")
    transaction = connection.begin()
    create_tenant(connection, "acme", "Acme")
    yield connection
    transaction.rollback()
    connection.close()
    engine.dispose()


def _source(**changes: Any) -> SourceInput:
    values: dict[str, Any] = {
        "tenant": "acme",
        "source_type": "conversation_message",
        "external_source_id": "slack:C42:1001",
        "content": MESSAGE,
        "created_by": "test",
        "author": "U7",
        "channel": "finance-analytics",
        "source_created_at": datetime(2026, 9, 20, 9, 30, tzinfo=UTC),
    }
    return SourceInput(**(values | changes))


def _classification(*categories: str, sensitive: bool = False, usefulness: str = "high") -> str:
    return json.dumps(
        {
            "categories": list(categories),
            "future_usefulness": usefulness,
            "stability": "ongoing",
            "contains_sensitive_information": sensitive,
            "reason": "test",
        }
    )


def _claim(subject: str, predicate: str, value: str, quote: str) -> dict[str, Any]:
    return {
        "statement": f"{subject} {predicate} {value}",
        "knowledge_type": "definition",
        "subject": subject,
        "subject_type": "business_concept",
        "predicate": predicate,
        "value": value,
        "unit": None,
        "valid_from": "2026-10-01",
        "valid_to": None,
        "date_evidence": "Starting October 1",
        "qualifiers": [],
        "epistemic_status": "observed",
        "evidence_quote": quote,
        "extraction_confidence": 0.9,
        "ambiguities": ["year of 'October 1' taken from the message time"],
    }


# The blueprint's two candidate claims (L4735-4757).
EXTRACTION = json.dumps(
    {
        "claims": [
            _claim(
                "active customer",
                "qualification_rule",
                "at least one completed paid transaction",
                "active customers must have completed at least one paid transaction",
            ),
            _claim(
                "Active Customer",
                "excluded_population",
                "trial users",
                "Trial users should no longer count",
            ),
        ]
    }
)


def _run(conn: Connection, replies: list[str], **source: Any):  # type: ignore[no-untyped-def]
    provider = FakeProvider(replies)
    outcome = ingest(
        _source(**source), StructuredGateway(provider, SPEC), PostgresMemoryStore(conn), SPEC.model
    )
    return outcome, provider


def _scalar(conn: Connection, sql: str, **params: Any) -> Any:
    return conn.execute(text(sql), params).scalar_one()


def test_definition_message_becomes_candidate_claims(conn: Connection) -> None:
    outcome, _ = _run(conn, [_classification("metric_definition_change"), EXTRACTION])

    assert outcome.status == "extracted" and len(outcome.claim_version_ids) == 2
    assert outcome.admission and "metric owner" in (outcome.admission.review_note or "")
    rows = conn.execute(
        text(
            "SELECT v.statement, v.lifecycle_status, v.review_status, v.epistemic_status, "
            "v.authority_kind, lower(v.valid_period) AS valid_from, upper_inf(v.valid_period) "
            "AS open_ended, c.subject_entity_id FROM memory.memory_claim_versions v "
            "JOIN memory.memory_claims c ON c.id = v.claim_id WHERE v.tenant_id = (SELECT id FROM tenants WHERE slug = 'acme') "
            "ORDER BY v.statement"
        )
    ).all()
    assert {(r.lifecycle_status, r.review_status) for r in rows} == {("candidate", "pending")}
    assert {r.authority_kind for r in rows} == {"user_statement"}
    assert all(str(r.valid_from) == "2026-10-01" and r.open_ended for r in rows)
    # "active customer" and "Active Customer" resolve to one entity.
    assert len({r.subject_entity_id for r in rows}) == 1

    # Each claim cites the exact characters of the source it came from.
    evidence = conn.execute(
        text(
            "SELECT locator, excerpt FROM memory.claim_evidence WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'acme') "
            "ORDER BY locator"
        )
    ).all()
    for locator, excerpt in evidence:
        start, end = (int(n) for n in locator.removeprefix("chars:").split("-"))
        assert MESSAGE[start:end] == excerpt

    run = conn.execute(
        text(
            "SELECT status, extractor_model, output FROM memory.ingestion_runs "
            "WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'acme')"
        )
    ).one()
    assert run.status == "succeeded" and run.extractor_model == "claude-opus-5-5"
    assert run.output["claims"][0]["ambiguities"]
    stored = _scalar(
        conn,
        "SELECT content FROM memory.source_contents WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'acme')",
    )
    assert stored == MESSAGE


def test_same_source_is_processed_once(conn: Connection) -> None:
    first, _ = _run(conn, [_classification("business_rule"), EXTRACTION])
    again, provider = _run(conn, [])
    assert again.status == "already_done" and again.run_id == first.run_id
    assert provider.calls == []  # no model call, no cost
    assert (
        _scalar(
            conn,
            "SELECT count(*) FROM memory.memory_claim_versions WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'acme')",
        )
        == 2
    )
    assert (
        _scalar(
            conn,
            "SELECT count(*) FROM memory.source_records WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'acme')",
        )
        == 1
    )


def test_chatter_is_not_remembered(conn: Connection) -> None:
    outcome, provider = _run(
        conn, [_classification("ordinary_conversation", usefulness="low")], content="Thanks!"
    )
    assert outcome.status == "skipped" and len(provider.calls) == 1  # no extraction call
    assert (
        _scalar(
            conn,
            "SELECT count(*) FROM memory.memory_claims WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'acme')",
        )
        == 0
    )
    assert (
        _scalar(
            conn,
            "SELECT status FROM memory.ingestion_runs WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'acme')",
        )
        == "succeeded"
    )


def test_failed_run_is_recorded_and_retried(conn: Connection) -> None:
    invented_date = EXTRACTION.replace("Starting October 1", "From the first of October")
    failed, _ = _run(conn, [_classification("business_rule")] + [invented_date] * 3)
    assert failed.status == "failed" and "date_evidence" in (failed.error or "")
    run = conn.execute(
        text(
            "SELECT status, error FROM memory.ingestion_runs WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'acme')"
        )
    ).one()
    assert run.status == "failed" and "date_evidence" in run.error

    retried, _ = _run(conn, [_classification("business_rule"), EXTRACTION])
    assert retried.status == "extracted" and retried.run_id == failed.run_id
    assert (
        _scalar(
            conn,
            "SELECT count(*) FROM memory.ingestion_runs WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'acme')",
        )
        == 1
    )


def test_only_approved_aliases_resolve_entities(conn: Connection) -> None:
    tenant = _scalar(conn, "SELECT id FROM tenants WHERE slug = 'acme'")
    entity = _scalar(
        conn,
        "INSERT INTO memory.business_entities (tenant_id, entity_type, canonical_key, "
        "canonical_name) VALUES (:t, 'business_concept', 'active_customer_definition', "
        "'Active customer') RETURNING id",
        t=tenant,
    )
    conn.execute(
        text(
            "INSERT INTO memory.entity_aliases (tenant_id, entity_id, alias, normalized_alias, "
            "review_status) VALUES (:t, :e, 'active customer', 'active customer', 'approved')"
        ),
        {"t": tenant, "e": entity},
    )
    _run(conn, [_classification("business_rule"), EXTRACTION])
    subjects = conn.execute(
        text(
            "SELECT DISTINCT subject_entity_id FROM memory.memory_claims WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'acme')"
        )
    )
    assert [row[0] for row in subjects] == [entity]
    pending = _scalar(
        conn,
        "SELECT count(*) FROM memory.entity_aliases WHERE review_status = 'pending' "
        "AND tenant_id = (SELECT id FROM tenants WHERE slug = 'acme')",
    )
    assert pending == 0  # the mention matched an existing alias, nothing new to review


def test_sensitive_sources_raise_claim_sensitivity(conn: Connection) -> None:
    _run(conn, [_classification("business_rule", sensitive=True), EXTRACTION])
    levels = conn.execute(
        text(
            "SELECT DISTINCT sensitivity FROM memory.memory_claims WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'acme')"
        )
    )
    assert [row[0] for row in levels] == ["confidential"]


def test_unknown_tenant_is_refused(conn: Connection) -> None:
    with pytest.raises(IngestionError, match="unknown tenant"):
        _run(conn, [], tenant="nobody")


def test_admission_policy() -> None:
    def classification(*categories: str, usefulness: str = "high", stability: str = "ongoing"):  # type: ignore[no-untyped-def]
        return SourceClassification.model_validate(
            {
                "categories": categories,
                "future_usefulness": usefulness,
                "stability": stability,
                "contains_sensitive_information": False,
                "reason": "r",
            }
        )

    assert not admit(classification("temporary_instruction")).extract
    assert not admit(classification("ordinary_conversation", "temporary_instruction")).extract
    assert not admit(classification("hypothesis", usefulness="low", stability="temporary")).extract
    assert admit(classification("correction", usefulness="low", stability="temporary")).extract
    assert admit(classification("hypothesis")).extract  # stored, as a hypothesis


def test_dates_must_come_from_the_source() -> None:
    data = json.loads(EXTRACTION)
    data["claims"][0]["date_evidence"] = "next quarter"
    problems = check_claim_extraction(ClaimExtraction.model_validate(data), MESSAGE)
    assert any("date_evidence" in p for p in problems)


def test_canonical_key() -> None:
    assert canonical_key("Active Customer") == canonical_key(" active   customer ")
    assert canonical_key("Net Revenue (BRL)") == "net_revenue_brl"
    assert canonical_key("収益").startswith("x_")
