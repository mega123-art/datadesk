"""Postgres implementation of the indexing port (`IndexStore`, task 1.10).

"Pending" means: no current projection for this representation and embedding model.
Writes are one transaction per batch, and all chunks of a source are in the same
batch, so a source is either fully indexed or not at all. ON CONFLICT DO NOTHING
makes a concurrent or repeated run harmless (the unique index decides).
"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import Connection, Engine, text

from datadesk.memory.indexing import (
    CHUNK_REPRESENTATION,
    CLAIM_REPRESENTATION,
    METRIC_REPRESENTATION,
    ClaimRow,
    IndexingError,
    MetricRow,
    ProjectionDraft,
    SourceRow,
)
from datadesk.shared.retrieval_models import Embeddings

_NOT_INDEXED = """
    NOT EXISTS (SELECT 1 FROM memory.search_projections p
                WHERE p.{column} = {item}.id AND p.representation_version = :rv
                  AND p.embedding_model = :model AND p.projection_state = 'current')
"""


def vector_literal(vector: Sequence[float]) -> str:
    """pgvector's text form, e.g. '[0.1,0.2]'. repr() keeps every digit of a float."""
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


class PostgresIndexStore:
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

    def _tenant_id(self, conn: Connection, tenant: str) -> UUID:
        tenant_id = conn.execute(
            text("SELECT id FROM tenants WHERE slug = :slug"), {"slug": tenant}
        ).scalar_one_or_none()
        if tenant_id is None:
            raise IndexingError(f"unknown tenant {tenant!r}")
        return tenant_id

    def pending_claims(self, tenant: str, model: str, limit: int) -> list[ClaimRow]:
        with self._unit() as conn:
            rows = conn.execute(
                text(
                    "SELECT v.id, e.canonical_name, c.predicate, v.statement, "
                    "v.object_value ->> 'value' AS value, v.unit, v.qualifiers "
                    "FROM memory.memory_claim_versions v "
                    "JOIN memory.memory_claims c ON c.id = v.claim_id "
                    "JOIN memory.business_entities e ON e.id = c.subject_entity_id "
                    "WHERE v.tenant_id = :t AND v.lifecycle_status <> 'deleted' AND "
                    + _NOT_INDEXED.format(column="claim_version_id", item="v")
                    + "ORDER BY v.created_at, v.id LIMIT :n"
                ),
                {
                    "t": self._tenant_id(conn, tenant),
                    "rv": CLAIM_REPRESENTATION,
                    "model": model,
                    "n": limit,
                },
            ).all()
        return [
            ClaimRow(
                r.id,
                r.canonical_name,
                r.predicate,
                r.statement,
                r.value,
                r.unit,
                {str(k): str(v) for k, v in r.qualifiers.items()},
            )
            for r in rows
        ]

    def pending_metrics(self, tenant: str, model: str, limit: int) -> list[MetricRow]:
        with self._unit() as conn:
            rows = conn.execute(
                text(
                    "SELECT mv.id, m.canonical_name, m.metric_key, mv.version_number, "
                    "mv.description, mv.grain, mv.unit "
                    "FROM semantic.metric_versions mv JOIN semantic.metrics m ON m.id = mv.metric_id "
                    "WHERE mv.tenant_id = :t AND mv.lifecycle_status <> 'deleted' AND "
                    + _NOT_INDEXED.format(column="metric_version_id", item="mv")
                    + "ORDER BY mv.created_at, mv.id LIMIT :n"
                ),
                {
                    "t": self._tenant_id(conn, tenant),
                    "rv": METRIC_REPRESENTATION,
                    "model": model,
                    "n": limit,
                },
            ).all()
        return [MetricRow(*r) for r in rows]

    def pending_sources(self, tenant: str, model: str, limit: int) -> list[SourceRow]:
        """Only retained sources with some text: purged or restricted content is
        never copied into a search projection."""
        with self._unit() as conn:
            rows = conn.execute(
                text(
                    "SELECT s.id, sc.content FROM memory.source_records s "
                    "JOIN memory.source_contents sc ON sc.source_record_id = s.id "
                    "WHERE s.tenant_id = :t AND s.retention_state = 'retained' "
                    "AND sc.content ~ '\\S' AND "
                    + _NOT_INDEXED.format(column="source_record_id", item="s")
                    + "ORDER BY s.captured_at, s.id LIMIT :n"
                ),
                {
                    "t": self._tenant_id(conn, tenant),
                    "rv": CHUNK_REPRESENTATION,
                    "model": model,
                    "n": limit,
                },
            ).all()
        return [SourceRow(r.id, r.content) for r in rows]

    def write(self, tenant: str, drafts: Sequence[ProjectionDraft], embeddings: Embeddings) -> int:
        if len(embeddings.vectors) != len(drafts):
            raise IndexingError(f"{len(embeddings.vectors)} vectors for {len(drafts)} drafts")
        inserted = 0
        with self._unit() as conn:
            tenant_id = self._tenant_id(conn, tenant)
            for draft, vector in zip(drafts, embeddings.vectors, strict=True):
                chunk = draft.chunk
                inserted += conn.execute(
                    text(
                        "INSERT INTO memory.search_projections (tenant_id, claim_version_id, "
                        "metric_version_id, source_record_id, representation_version, "
                        "searchable_text, embedding, embedding_model, chunk_index, chunk_start, "
                        "chunk_end) VALUES (:t, :claim, :metric, :source, :rv, :text, "
                        "CAST(:e AS vector), :model, :i, :a, :b) ON CONFLICT DO NOTHING"
                    ),
                    {
                        "t": tenant_id,
                        "claim": draft.target_id if draft.target_type == "claim_version" else None,
                        "metric": draft.target_id
                        if draft.target_type == "metric_version"
                        else None,
                        "source": draft.target_id if draft.target_type == "source" else None,
                        "rv": draft.representation_version,
                        "text": draft.text,
                        "e": vector_literal(vector),
                        "model": embeddings.model,
                        "i": chunk.index if chunk else None,
                        "a": chunk.start if chunk else None,
                        "b": chunk.end if chunk else None,
                    },
                ).rowcount
        return inserted
