"""Postgres implementation of the retrieval port (`RetrievalStore`, task 1.10).

Every hard filter is written once below and reused by all three search methods.
Lexical and semantic search first collect the allowed projections in a MATERIALIZED
CTE, then score only those: the planner can never take an index's top results and
filter them afterwards (7.12 §5.1). Vector search is exact (ADR-0002). BM25 corpus
statistics are shared by all tenants of the index; isolating them is task 1.14.
"""

import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, Row, text

from datadesk.memory.indexing import (
    CHUNK_REPRESENTATION,
    CLAIM_REPRESENTATION,
    METRIC_REPRESENTATION,
)
from datadesk.memory.retrieval import Candidate, RetrievalError, TraceRecord
from datadesk.memory.retrieval_contracts import EntityName, EvidenceRef, RetrievalRequest
from datadesk.persistence.index_store import vector_literal

BM25_INDEX = "memory.search_projections_bm25_idx"
_KNOWN = "coalesce(CAST(:known AS timestamptz), now())"
_PERIOD = "daterange(CAST(:vf AS date), CAST(:vt AS date), '[)')"  # NULL ends are open

# ── The hard filters, once ───────────────────────────────────────────────────

_CLAIM_ALLOWED = f"""
    v.tenant_id = :t
    AND (c.scope_type || ':' || coalesce(c.scope_id, '')) = ANY(CAST(:scopes AS text[]))
    AND c.sensitivity = ANY(CAST(:levels AS text[]))
    AND v.lifecycle_status NOT IN ('deleted', 'rejected')
    AND NOT (CAST(:governed AS boolean) AND v.lifecycle_status = 'candidate')
    AND v.recorded_period @> {_KNOWN}
    AND v.valid_period && {_PERIOD}
"""
# The registry is tenant-wide and ordinary: visible only with the tenant-wide scope.
_METRIC_ALLOWED = f"""
    mv.tenant_id = :t
    AND 'tenant:' = ANY(CAST(:scopes AS text[]))
    AND mv.lifecycle_status NOT IN ('deleted', 'rejected')
    AND NOT (CAST(:governed AS boolean) AND mv.lifecycle_status = 'candidate')
    AND mv.recorded_period @> {_KNOWN}
    AND mv.valid_period && {_PERIOD}
"""
# Source text has no valid period; it exists for a "known then" question only once captured.
_SOURCE_ALLOWED = f"""
    s.tenant_id = :t
    AND (s.scope_type || ':' || coalesce(s.scope_id, '')) = ANY(CAST(:scopes AS text[]))
    AND s.sensitivity = ANY(CAST(:levels AS text[]))
    AND s.retention_state = 'retained'
    AND s.captured_at <= {_KNOWN}
"""

# Uniform columns for every kind of candidate.
_CLAIM_COLUMNS = """
    'claim_version' AS item_type, v.id AS item_id, v.statement AS item_text,
    v.lifecycle_status, v.review_status, v.epistemic_status, v.authority_kind,
    NULL::text AS approved_by, c.subject_entity_id,
    lower(v.valid_period) AS valid_from, upper(v.valid_period) AS valid_to,
    NULL::uuid AS source_record_id, NULL::int AS chunk_start, NULL::int AS chunk_end,
    v.version_number, NULL::text AS source_type, NULL::text AS source_external_id
"""
_METRIC_COLUMNS = """
    'metric_version' AS item_type, mv.id AS item_id,
    m.canonical_name || ' (definition v' || mv.version_number || '): ' || mv.description
        AS item_text,
    mv.lifecycle_status, mv.review_status, NULL::text AS epistemic_status,
    'metric_registry' AS authority_kind, mv.approved_by, NULL::uuid AS subject_entity_id,
    lower(mv.valid_period) AS valid_from, upper(mv.valid_period) AS valid_to,
    NULL::uuid AS source_record_id, NULL::int AS chunk_start, NULL::int AS chunk_end,
    mv.version_number, NULL::text AS source_type, NULL::text AS source_external_id
"""
_CHUNK_COLUMNS = """
    'source_chunk' AS item_type, p.id AS item_id, p.searchable_text AS item_text,
    NULL::text AS lifecycle_status, NULL::text AS review_status, NULL::text AS epistemic_status,
    NULL::text AS authority_kind, NULL::text AS approved_by, NULL::uuid AS subject_entity_id,
    NULL::date AS valid_from, NULL::date AS valid_to,
    s.id AS source_record_id, p.chunk_start, p.chunk_end,
    NULL::int AS version_number, s.source_type, s.external_source_id AS source_external_id
"""
_CURRENT = "p.projection_state = 'current' AND p.embedding_model = :model"

# Allowed projections, for the text and vector searches.
_ELIGIBLE = f"""
WITH eligible AS MATERIALIZED (
    SELECT {_CLAIM_COLUMNS}, p.searchable_text, p.embedding
    FROM memory.search_projections p
    JOIN memory.memory_claim_versions v ON v.id = p.claim_version_id
    JOIN memory.memory_claims c ON c.id = v.claim_id
    WHERE {_CURRENT} AND p.representation_version = '{CLAIM_REPRESENTATION}'
      AND {_CLAIM_ALLOWED}
    UNION ALL
    SELECT {_METRIC_COLUMNS}, p.searchable_text, p.embedding
    FROM memory.search_projections p
    JOIN semantic.metric_versions mv ON mv.id = p.metric_version_id
    JOIN semantic.metrics m ON m.id = mv.metric_id
    WHERE {_CURRENT} AND p.representation_version = '{METRIC_REPRESENTATION}'
      AND {_METRIC_ALLOWED}
    UNION ALL
    SELECT {_CHUNK_COLUMNS}, p.searchable_text, p.embedding
    FROM memory.search_projections p
    JOIN memory.source_records s ON s.id = p.source_record_id
    WHERE {_CURRENT} AND p.representation_version = '{CHUNK_REPRESENTATION}'
      AND {_SOURCE_ALLOWED}
)
"""
_OUT = (
    "item_type, item_id, item_text, lifecycle_status, review_status, epistemic_status, "
    "authority_kind, approved_by, subject_entity_id, valid_from, valid_to, source_record_id, "
    "chunk_start, chunk_end, version_number, source_type, source_external_id"
)


def _candidate(row: Row[Any]) -> Candidate:
    return Candidate(
        item_type=row.item_type,
        item_id=row.item_id,
        text=row.item_text,
        lifecycle_status=row.lifecycle_status,
        review_status=row.review_status,
        epistemic_status=row.epistemic_status,
        authority_kind=row.authority_kind,
        approved_by=row.approved_by,
        subject_entity_id=row.subject_entity_id,
        valid_from=row.valid_from,
        valid_to=row.valid_to,
        source_record_id=row.source_record_id,
        chunk_start=row.chunk_start,
        chunk_end=row.chunk_end,
        version_number=row.version_number,
        source_type=row.source_type,
        source_external_id=row.source_external_id,
    )


class PostgresRetrievalStore:
    def __init__(self, bind: Engine | Connection) -> None:
        self._bind = bind

    @contextmanager
    def _read(self, request: RetrievalRequest) -> Iterator[tuple[Connection, dict[str, Any]]]:
        """A connection and the hard-filter parameters for this request."""
        if isinstance(self._bind, Engine):
            with self._bind.connect() as conn:
                yield conn, self._params(conn, request)
        else:
            yield self._bind, self._params(self._bind, request)

    @staticmethod
    def _params(conn: Connection, request: RetrievalRequest) -> dict[str, Any]:
        tenant_id = conn.execute(
            text("SELECT id FROM tenants WHERE slug = :slug"), {"slug": request.tenant}
        ).scalar_one_or_none()
        if tenant_id is None:
            raise RetrievalError(f"unknown tenant {request.tenant!r}")
        return {
            "t": tenant_id,
            "scopes": [f"{kind}:{scope_id or ''}" for kind, scope_id in request.access.scopes],
            "levels": list(request.access.sensitivity_levels),
            "governed": request.eligibility == "governed_only",
            "known": request.known_at,
            "vf": request.valid_from,
            "vt": request.valid_to,
            "entities": list(request.entity_ids),
        }

    def lexical(
        self, request: RetrievalRequest, query: str, model: str, limit: int
    ) -> list[Candidate]:
        with self._read(request) as (conn, params):
            rows = conn.execute(
                text(
                    _ELIGIBLE + f"SELECT {_OUT} FROM (SELECT *, searchable_text <@> "
                    f"to_bm25query(:q, '{BM25_INDEX}') AS score FROM eligible) scored "
                    "WHERE score < 0 ORDER BY score, item_id LIMIT :n"  # 0 means no match
                ),
                params | {"model": model, "q": query, "n": limit},
            ).all()
        return [_candidate(r) for r in rows]

    def semantic(
        self, request: RetrievalRequest, vector: Sequence[float], model: str, limit: int
    ) -> list[Candidate]:
        with self._read(request) as (conn, params):
            rows = conn.execute(
                text(
                    _ELIGIBLE + f"SELECT {_OUT} FROM eligible WHERE embedding IS NOT NULL "
                    "ORDER BY embedding <=> CAST(:qv AS vector), item_id LIMIT :n"
                ),
                params | {"model": model, "qv": vector_literal(vector), "n": limit},
            ).all()
        return [_candidate(r) for r in rows]

    def structured(self, request: RetrievalRequest, limit: int) -> list[Candidate]:
        if not request.entity_ids:
            return []
        with self._read(request) as (conn, params):
            rows = conn.execute(
                text(
                    f"SELECT {_OUT} FROM ("
                    f"  SELECT {_CLAIM_COLUMNS}, lower(v.recorded_period) AS recorded_from"
                    "   FROM memory.memory_claim_versions v"
                    "   JOIN memory.memory_claims c ON c.id = v.claim_id"
                    "   WHERE c.subject_entity_id = ANY(CAST(:entities AS uuid[]))"
                    f"    AND {_CLAIM_ALLOWED}"
                    "  UNION ALL"
                    f"  SELECT {_METRIC_COLUMNS}, lower(mv.recorded_period) AS recorded_from"
                    "   FROM semantic.metric_versions mv"
                    "   JOIN semantic.metrics m ON m.id = mv.metric_id"
                    "   WHERE m.metric_key IN (SELECT e.canonical_key FROM memory.business_entities e"
                    "         WHERE e.id = ANY(CAST(:entities AS uuid[])) AND e.entity_type = 'metric'"
                    "           AND e.tenant_id = :t)"
                    f"    AND {_METRIC_ALLOWED}"
                    ") found "
                    # Dated before undated; recency only breaks ties (it is not authority).
                    "ORDER BY (valid_from IS NOT NULL OR valid_to IS NOT NULL) DESC, "
                    "recorded_from DESC, item_id LIMIT :n"
                ),
                params | {"n": limit},
            ).all()
        return [_candidate(r) for r in rows]

    def evidence(
        self, request: RetrievalRequest, claim_version_ids: Sequence[UUID]
    ) -> dict[UUID, tuple[tuple[EvidenceRef, ...], int]]:
        if not claim_version_ids:
            return {}
        found: dict[UUID, tuple[list[EvidenceRef], int]] = {i: ([], 0) for i in claim_version_ids}
        with self._read(request) as (conn, params):
            rows = conn.execute(
                text(
                    "SELECT ce.claim_version_id, ce.source_record_id, ce.evidence_role, "
                    "ce.locator, ce.excerpt, s.source_type, s.external_source_id, "
                    "((s.scope_type || ':' || coalesce(s.scope_id, '')) = "
                    "  ANY(CAST(:scopes AS text[])) "
                    " AND s.sensitivity = ANY(CAST(:levels AS text[])) "
                    " AND s.retention_state = 'retained') AS visible "
                    "FROM memory.claim_evidence ce "
                    "JOIN memory.source_records s ON s.id = ce.source_record_id "
                    "WHERE ce.tenant_id = :t AND ce.claim_version_id = ANY(CAST(:ids AS uuid[])) "
                    "ORDER BY ce.created_at, ce.id"
                ),
                params | {"ids": list(claim_version_ids)},
            ).all()
        for row in rows:
            refs, withheld = found[row.claim_version_id]
            if row.visible:
                refs.append(
                    EvidenceRef(
                        row.source_record_id,
                        row.evidence_role,
                        row.locator,
                        row.excerpt,
                        row.source_type,
                        row.external_source_id,
                    )
                )
            else:
                found[row.claim_version_id] = (refs, withheld + 1)
        return {i: (tuple(refs), withheld) for i, (refs, withheld) in found.items()}

    def unindexed(self, request: RetrievalRequest, model: str) -> int:
        with self._read(request) as (conn, params):
            return int(
                conn.execute(
                    text(
                        "SELECT count(*) FROM memory.memory_claim_versions v "
                        "JOIN memory.memory_claims c ON c.id = v.claim_id "
                        f"WHERE {_CLAIM_ALLOWED} AND NOT EXISTS ("
                        "  SELECT 1 FROM memory.search_projections p "
                        f"  WHERE p.claim_version_id = v.id AND {_CURRENT}"
                        f"    AND p.representation_version = '{CLAIM_REPRESENTATION}')"
                    ),
                    params | {"model": model},
                ).scalar_one()
            )

    def rejections(self, request: RetrievalRequest) -> Mapping[str, int]:
        """Counted within this tenant only, for the operator's trace."""
        if not request.entity_ids:
            return {}
        with self._read(request) as (conn, params):
            row = conn.execute(
                text(
                    "SELECT "
                    "count(*) FILTER (WHERE (c.scope_type || ':' || coalesce(c.scope_id, '')) "
                    "  <> ALL(CAST(:scopes AS text[]))) AS scope, "
                    "count(*) FILTER (WHERE c.sensitivity <> ALL(CAST(:levels AS text[]))) "
                    "  AS sensitivity, "
                    "count(*) FILTER (WHERE v.lifecycle_status IN ('deleted', 'rejected')) "
                    "  AS lifecycle, "
                    "count(*) FILTER (WHERE CAST(:governed AS boolean) "
                    "  AND v.lifecycle_status = 'candidate') AS not_governed, "
                    f"count(*) FILTER (WHERE NOT v.recorded_period @> {_KNOWN}) "
                    "  AS not_recorded_then, "
                    f"count(*) FILTER (WHERE NOT v.valid_period && {_PERIOD}) AS other_period "
                    "FROM memory.memory_claim_versions v "
                    "JOIN memory.memory_claims c ON c.id = v.claim_id "
                    "WHERE v.tenant_id = :t AND c.subject_entity_id = ANY(CAST(:entities AS uuid[]))"
                ),
                params,
            ).one()
        return {k: v for k, v in row._mapping.items() if v}

    def resolve_entities(
        self, tenant: str, keys: Sequence[str], aliases: Sequence[str]
    ) -> list[UUID]:
        """Exact canonical key, or an approved alias; any entity type, active only.
        Pending aliases (proposed by extraction, unreviewed) never decide identity."""
        with self._bind.connect() if isinstance(self._bind, Engine) else _same(self._bind) as conn:
            rows = conn.execute(
                text(
                    "SELECT e.id FROM memory.business_entities e "
                    "JOIN tenants t ON t.id = e.tenant_id AND t.slug = :tenant "
                    "WHERE e.lifecycle_state = 'active' AND (e.canonical_key = ANY(:keys) "
                    "OR EXISTS (SELECT 1 FROM memory.entity_aliases a WHERE a.entity_id = e.id "
                    "  AND a.normalized_alias = ANY(:aliases) "
                    "  AND a.review_status IN ('approved', 'not_required'))) "
                    "ORDER BY e.canonical_key, e.id"
                ),
                {"tenant": tenant, "keys": list(keys), "aliases": list(aliases)},
            ).all()
        return [r.id for r in rows]

    def entity_names(self, tenant: str, entity_ids: Sequence[UUID]) -> list[EntityName]:
        if not entity_ids:
            return []
        sql = text(
            "SELECT e.id, e.entity_type, e.canonical_name FROM memory.business_entities e "
            "JOIN tenants t ON t.id = e.tenant_id "
            "WHERE t.slug = :tenant AND e.id = ANY(CAST(:ids AS uuid[]))"
        )
        params = {"tenant": tenant, "ids": list(entity_ids)}
        if isinstance(self._bind, Engine):
            with self._bind.connect() as conn:
                rows = conn.execute(sql, params).all()
        else:
            rows = self._bind.execute(sql, params).all()
        found = {row.id: EntityName(row.id, row.entity_type, row.canonical_name) for row in rows}
        return [found[i] for i in entity_ids if i in found]

    def save_trace(self, tenant: str, trace: TraceRecord) -> UUID:
        params = {
            "tenant": tenant,
            "by": trace.requested_by,
            "hash": trace.question_hash,
            "version": trace.retrieval_version,
            "im": trace.interpreter_model,
            "ipv": trace.interpreter_prompt_version,
            "em": trace.embedding_model,
            "rm": trace.rerank_model,
            "settings": json.dumps(trace.settings),
            "counts": json.dumps(trace.counts),
            "selected": json.dumps(list(trace.selected)),
            "status": trace.status,
            "error": trace.error,
            "ms": trace.duration_ms,
        }
        sql = text(
            "INSERT INTO memory.retrieval_traces (tenant_id, requested_by, question_hash, "
            "retrieval_version, interpreter_model, interpreter_prompt_version, embedding_model, "
            "rerank_model, settings, counts, selected, status, error, duration_ms) "
            "SELECT t.id, :by, :hash, :version, :im, :ipv, :em, :rm, CAST(:settings AS jsonb), "
            "CAST(:counts AS jsonb), CAST(:selected AS jsonb), :status, :error, :ms "
            "FROM tenants t WHERE t.slug = :tenant RETURNING id"
        )
        if isinstance(self._bind, Engine):
            with self._bind.begin() as conn:
                trace_id = conn.execute(sql, params).scalar_one_or_none()
        else:
            with self._bind.begin_nested():
                trace_id = self._bind.execute(sql, params).scalar_one_or_none()
        if trace_id is None:
            raise RetrievalError(f"unknown tenant {tenant!r}")
        return trace_id


@contextmanager
def _same(conn: Connection) -> Iterator[Connection]:
    yield conn
