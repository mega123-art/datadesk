"""Postgres implementation of the summary port (`SummaryStore`, task 1.12).

Scope, sensitivity and underlying sources are computed here from the main tables: a
claim from its own scope and its evidence links, a chunk from the source it was cut
from, a metric version from the tenant-wide registry. An item that is not this
tenant's stops the save.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, Row, text

from datadesk.memory.retrieval_contracts import SENSITIVITY_ORDER
from datadesk.memory.summaries import SummaryError
from datadesk.memory.summary_contracts import MemorySummary, SourceItem, SummaryStatement


class PostgresSummaryStore:
    def __init__(self, bind: Engine | Connection) -> None:
        self._bind = bind

    @contextmanager
    def _unit(self) -> Iterator[Connection]:
        """One transaction. Given a connection (tests), a savepoint inside it."""
        if isinstance(self._bind, Engine):
            with self._bind.begin() as conn:
                yield conn
        else:
            with self._bind.begin_nested():
                yield self._bind

    @staticmethod
    def _tenant_id(conn: Connection, tenant: str) -> UUID:
        tenant_id = conn.execute(
            text("SELECT id FROM tenants WHERE slug = :slug"), {"slug": tenant}
        ).scalar_one_or_none()
        if tenant_id is None:
            raise SummaryError(f"unknown tenant {tenant!r}")
        return tenant_id  # type: ignore[no-any-return]

    def find(self, tenant: str, fingerprint: str) -> MemorySummary | None:
        with self._unit() as conn:
            row = conn.execute(
                text(
                    "SELECT s.* FROM memory.memory_summaries s JOIN tenants t ON t.id = s.tenant_id "
                    "WHERE t.slug = :tenant AND s.fingerprint = :fp"
                ),
                {"tenant": tenant, "fp": fingerprint},
            ).one_or_none()
        return _summary(row) if row else None

    def save(self, tenant: str, summary: MemorySummary) -> MemorySummary:
        if not summary.source_items or not summary.statements:
            raise SummaryError("a summary needs at least one item and one statement")
        with self._unit() as conn:
            tenant_id = self._tenant_id(conn, tenant)
            scopes, levels, sources = self._origin(conn, tenant_id, summary.source_items)
            highest = max(levels, key=SENSITIVITY_ORDER.index)  # type: ignore[arg-type]
            conn.execute(
                text(
                    "INSERT INTO memory.memory_summaries (id, tenant_id, fingerprint, "
                    "summary_version, model, statements, source_items, source_record_ids, "
                    "required_scopes, max_sensitivity, coverage_notes, generated_at) "
                    "VALUES (:id, :t, :fp, :version, :model, CAST(:statements AS jsonb), "
                    "CAST(:items AS jsonb), CAST(:sources AS uuid[]), CAST(:scopes AS text[]), "
                    ":sensitivity, CAST(:coverage AS jsonb), :at) "
                    "ON CONFLICT (tenant_id, fingerprint) DO NOTHING"
                ),
                {
                    "id": summary.summary_id,
                    "t": tenant_id,
                    "fp": summary.fingerprint,
                    "version": summary.summary_version,
                    "model": summary.model,
                    "statements": json.dumps([s.model_dump() for s in summary.statements]),
                    "items": json.dumps(
                        [
                            {"item_type": i.item_type, "item_id": str(i.item_id)}
                            for i in summary.source_items
                        ]
                    ),
                    "sources": sorted(sources, key=str),
                    "scopes": sorted(scopes),
                    "sensitivity": highest,
                    "coverage": json.dumps(list(summary.coverage_notes)),
                    "at": summary.generated_at,
                },
            )
        stored = self.find(tenant, summary.fingerprint)
        assert stored is not None  # just written, or already there
        return stored

    @staticmethod
    def _origin(
        conn: Connection, tenant_id: UUID, items: tuple[SourceItem, ...]
    ) -> tuple[set[str], set[str], set[UUID]]:
        """Scopes, sensitivities and underlying source records of the items."""
        ids = {
            kind: [i.item_id for i in items if i.item_type == kind]
            for kind in ("claim_version", "source_chunk", "metric_version")
        }
        params = {"t": tenant_id}
        claims = conn.execute(
            text(
                "SELECT v.id, c.scope_type || ':' || coalesce(c.scope_id, '') AS scope, "
                "c.sensitivity, (SELECT array_agg(ce.source_record_id) FROM memory.claim_evidence ce "
                " WHERE ce.claim_version_id = v.id) AS sources "
                "FROM memory.memory_claim_versions v JOIN memory.memory_claims c ON c.id = v.claim_id "
                "WHERE v.tenant_id = :t AND v.id = ANY(CAST(:ids AS uuid[]))"
            ),
            params | {"ids": ids["claim_version"]},
        ).all()
        chunks = conn.execute(
            text(
                "SELECT p.id, s.scope_type || ':' || coalesce(s.scope_id, '') AS scope, "
                "s.sensitivity, ARRAY[s.id] AS sources "
                "FROM memory.search_projections p JOIN memory.source_records s "
                "ON s.id = p.source_record_id "
                "WHERE p.tenant_id = :t AND p.id = ANY(CAST(:ids AS uuid[]))"
            ),
            params | {"ids": ids["source_chunk"]},
        ).all()
        metrics = conn.execute(
            text(
                "SELECT mv.id FROM semantic.metric_versions mv "
                "WHERE mv.tenant_id = :t AND mv.id = ANY(CAST(:ids AS uuid[]))"
            ),
            params | {"ids": ids["metric_version"]},
        ).all()
        found = {r.id for r in (*claims, *chunks, *metrics)}
        missing = [i for i in items if i.item_id not in found]
        if missing:
            raise SummaryError(f"{len(missing)} summarised item(s) are not this tenant's")
        scopes = {r.scope for r in (*claims, *chunks)} | ({"tenant:"} if metrics else set())
        levels = {r.sensitivity for r in (*claims, *chunks)} | ({"ordinary"} if metrics else set())
        sources = {s for r in (*claims, *chunks) for s in (r.sources or [])}
        return scopes, levels, sources

    def delete_for_source(self, tenant: str, source_record_id: UUID) -> int:
        with self._unit() as conn:
            tenant_id = self._tenant_id(conn, tenant)
            result = conn.execute(
                text(
                    "DELETE FROM memory.memory_summaries WHERE tenant_id = :t "
                    "AND source_record_ids @> ARRAY[CAST(:s AS uuid)]"
                ),
                {"t": tenant_id, "s": source_record_id},
            )
            return int(result.rowcount)


def _summary(row: Row[Any]) -> MemorySummary:
    return MemorySummary(
        summary_id=row.id,
        statements=tuple(SummaryStatement.model_validate(s) for s in row.statements),
        source_items=tuple(
            SourceItem(i["item_type"], UUID(i["item_id"])) for i in row.source_items
        ),
        fingerprint=row.fingerprint,
        generated_at=row.generated_at,
        summary_version=row.summary_version,
        model=row.model,
        coverage_notes=tuple(row.coverage_notes),
        required_scopes=tuple(row.required_scopes),
        max_sensitivity=row.max_sensitivity,
    )
