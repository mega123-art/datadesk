"""Postgres implementation of the memory ingestion port (`MemoryStore`).

Three short transactions per source, none open during model calls:
  begin  - capture the source and its content, create or reopen the ingestion run;
  finish - write entities, claims, versions and evidence, and close the run;
  fail   - record the error so the run can be retried.
A crash between them leaves a run that is not 'succeeded', so the next attempt
retries it; claims are only ever written together with the run's success.
Concurrent runs of the same source are made safe in task 1.9.
"""

import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, text

from datadesk.memory.ingestion import (
    PIPELINE_ACTOR,
    ExtractorInfo,
    IngestionError,
    NormalizedClaim,
    RunHandle,
    SourceInput,
)


class PostgresMemoryStore:
    def __init__(self, bind: Engine | Connection, actor: str = PIPELINE_ACTOR) -> None:
        self._bind = bind
        self._actor = actor

    @contextmanager
    def _unit(self) -> Iterator[Connection]:
        """One transaction. Given a connection (tests), a savepoint inside it."""
        if isinstance(self._bind, Engine):
            with self._bind.begin() as conn:
                self._set_actor(conn)
                yield conn
        else:
            with self._bind.begin_nested():
                self._set_actor(self._bind)
                yield self._bind

    def _set_actor(self, conn: Connection) -> None:
        conn.execute(text("SELECT set_config('datadesk.actor', :a, true)"), {"a": self._actor})

    def begin(self, source: SourceInput, extractor: ExtractorInfo) -> RunHandle:
        with self._unit() as conn:
            tenant_id = conn.execute(
                text("SELECT id FROM tenants WHERE slug = :slug"), {"slug": source.tenant}
            ).scalar_one_or_none()
            if tenant_id is None:
                raise IngestionError(f"unknown tenant {source.tenant!r}")

            source_id = self._capture(conn, tenant_id, source)
            row = conn.execute(
                text(
                    "SELECT id, status FROM memory.ingestion_runs "
                    "WHERE tenant_id = :t AND idempotency_key = :k FOR UPDATE"
                ),
                {"t": tenant_id, "k": source.idempotency_key},
            ).one_or_none()
            if row is None:
                run_id = conn.execute(
                    text(
                        "INSERT INTO memory.ingestion_runs (tenant_id, source_record_id, "
                        "idempotency_key, extractor_kind, extractor_model, extractor_version, "
                        "prompt_version, schema_version) "
                        "VALUES (:t, :s, :k, 'llm', :model, :version, :prompt, :schema) "
                        "RETURNING id"
                    ),
                    {
                        "t": tenant_id,
                        "s": source_id,
                        "k": source.idempotency_key,
                        "model": extractor.model,
                        "version": extractor.version,
                        "prompt": extractor.prompt_version,
                        "schema": extractor.schema_version,
                    },
                ).scalar_one()
                return RunHandle(tenant_id, source_id, run_id, "new")
            if row.status == "succeeded":
                return RunHandle(tenant_id, source_id, row.id, "done")
            conn.execute(
                text(
                    "UPDATE memory.ingestion_runs SET status = 'running', completed_at = NULL, "
                    "error = NULL, output = NULL, validation_status = 'pending' WHERE id = :id"
                ),
                {"id": row.id},
            )
            return RunHandle(tenant_id, source_id, row.id, "retry")

    def _capture(self, conn: Connection, tenant_id: UUID, source: SourceInput) -> UUID:
        """Stage 1: the source record and its content, captured once."""
        metadata = {k: v for k, v in (("author", source.author), ("channel", source.channel)) if v}
        params = {
            "t": tenant_id,
            "type": source.source_type,
            "ext": source.external_source_id,
            "hash": source.content_hash,
            "meta": json.dumps(metadata),
            "created_at": source.source_created_at,
            "by": source.created_by,
            "scope_type": source.scope_type,
            "scope_id": source.scope_id,
            "sensitivity": source.sensitivity,
        }
        source_id = conn.execute(
            text(
                "INSERT INTO memory.source_records (tenant_id, source_type, external_source_id, "
                "content_hash, content_location, metadata, source_created_at, created_by, "
                "scope_type, scope_id, sensitivity) "
                "VALUES (:t, :type, :ext, :hash, 'db:memory.source_contents', "
                "CAST(:meta AS jsonb), :created_at, :by, :scope_type, :scope_id, :sensitivity) "
                "ON CONFLICT (tenant_id, source_type, external_source_id, content_hash) DO NOTHING "
                "RETURNING id"
            ),
            params,
        ).scalar_one_or_none()
        if source_id is None:
            return conn.execute(
                text(
                    "SELECT id FROM memory.source_records WHERE tenant_id = :t "
                    "AND source_type = :type AND external_source_id = :ext AND content_hash = :hash"
                ),
                params,
            ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO memory.source_contents (source_record_id, tenant_id, content) "
                "VALUES (:s, :t, :content)"
            ),
            {"s": source_id, "t": tenant_id, "content": source.content},
        )
        return source_id

    def finish(
        self, run: RunHandle, claims: Sequence[NormalizedClaim], output: Mapping[str, Any]
    ) -> tuple[UUID, ...]:
        with self._unit() as conn:
            status = conn.execute(
                text("SELECT status FROM memory.ingestion_runs WHERE id = :id FOR UPDATE"),
                {"id": run.run_id},
            ).scalar_one()
            if status != "running":
                raise IngestionError(f"run {run.run_id} is {status}, not running")

            ids = tuple(self._write_claim(conn, run, claim) for claim in claims)
            record = dict(output) | {
                "claims": [
                    {"claim_version_id": str(version_id), "ambiguities": list(claim.ambiguities)}
                    for version_id, claim in zip(ids, claims, strict=True)
                ]
            }
            conn.execute(
                text(
                    "UPDATE memory.ingestion_runs SET status = 'succeeded', "
                    "validation_status = 'passed', completed_at = now(), "
                    "output = CAST(:output AS jsonb) WHERE id = :id"
                ),
                {"id": run.run_id, "output": json.dumps(record)},
            )
            return ids

    def _write_claim(self, conn: Connection, run: RunHandle, claim: NormalizedClaim) -> UUID:
        entity_id = self._resolve_entity(conn, run, claim)
        scope = conn.execute(
            text("SELECT scope_type, scope_id FROM memory.source_records WHERE id = :s"),
            {"s": run.source_id},
        ).one()
        claim_id = conn.execute(
            text(
                "INSERT INTO memory.memory_claims (tenant_id, knowledge_type, subject_entity_id, "
                "predicate, scope_type, scope_id, sensitivity, created_by) "
                "VALUES (:t, :kind, :entity, :predicate, :scope_type, :scope_id, :sensitivity, "
                ":by) RETURNING id"
            ),
            {
                "t": run.tenant_id,
                "kind": claim.knowledge_type,
                "entity": entity_id,
                "predicate": claim.predicate,
                "scope_type": scope.scope_type,
                "scope_id": scope.scope_id,
                "sensitivity": claim.sensitivity,
                "by": self._actor,
            },
        ).scalar_one()
        # Remembering is not trusting: every extracted claim starts as a pending candidate.
        version_id = conn.execute(
            text(
                "INSERT INTO memory.memory_claim_versions (tenant_id, claim_id, version_number, "
                "statement, object_value, unit, qualifiers, epistemic_status, lifecycle_status, "
                "review_status, authority_kind, extraction_confidence, valid_period, "
                "ingestion_run_id, created_by) "
                "VALUES (:t, :claim, 1, :statement, CAST(:value AS jsonb), :unit, "
                "CAST(:qualifiers AS jsonb), :epistemic, 'candidate', 'pending', :authority, "
                ":confidence, daterange(CAST(:vf AS date), CAST(:vt AS date), '[)'), :run, :by) "
                "RETURNING id"
            ),
            {
                "t": run.tenant_id,
                "claim": claim_id,
                "statement": claim.statement,
                "value": json.dumps({"value": claim.value}),
                "unit": claim.unit,
                "qualifiers": json.dumps(dict(claim.qualifiers)),
                "epistemic": claim.epistemic_status,
                "authority": claim.authority_kind,
                "confidence": claim.extraction_confidence,
                "vf": claim.valid_from,
                "vt": claim.valid_to,
                "run": run.run_id,
                "by": self._actor,
            },
        ).scalar_one()
        for span in claim.evidence:
            conn.execute(
                text(
                    "INSERT INTO memory.claim_evidence (tenant_id, claim_version_id, "
                    "source_record_id, evidence_role, locator, excerpt, created_by) "
                    "VALUES (:t, :v, :s, 'supports', :locator, :excerpt, :by) "
                    "ON CONFLICT DO NOTHING"
                ),
                {
                    "t": run.tenant_id,
                    "v": version_id,
                    "s": run.source_id,
                    "locator": span.locator,
                    "excerpt": span.text,
                    "by": self._actor,
                },
            )
        return version_id

    def _resolve_entity(self, conn: Connection, run: RunHandle, claim: NormalizedClaim) -> UUID:
        """Exact match on the canonical key or an approved alias; otherwise a new entity
        whose alias awaits review. Fuzzy matching and merges are task 1.7."""
        params = {
            "t": run.tenant_id,
            "type": claim.subject_type,
            "key": claim.subject_key,
            "alias": claim.subject_alias,
            "name": claim.subject_name,
            "s": run.source_id,
        }
        entity_id = conn.execute(
            text(
                "SELECT e.id FROM memory.business_entities e "
                "WHERE e.tenant_id = :t AND e.entity_type = :type AND (e.canonical_key = :key "
                "OR EXISTS (SELECT 1 FROM memory.entity_aliases a WHERE a.entity_id = e.id "
                "AND a.normalized_alias = :alias "
                "AND a.review_status IN ('approved', 'not_required'))) "
                "ORDER BY (e.canonical_key = :key) DESC LIMIT 1"
            ),
            params,
        ).scalar_one_or_none()
        if entity_id is None:
            entity_id = conn.execute(
                text(
                    "INSERT INTO memory.business_entities (tenant_id, entity_type, canonical_key, "
                    "canonical_name) VALUES (:t, :type, :key, :name) RETURNING id"
                ),
                params,
            ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO memory.entity_aliases (tenant_id, entity_id, alias, "
                "normalized_alias, source_record_id) VALUES (:t, :e, :name, :alias, :s) "
                "ON CONFLICT (tenant_id, entity_id, normalized_alias) DO NOTHING"
            ),
            params | {"e": entity_id},
        )
        return entity_id

    def fail(self, run: RunHandle, error: str) -> None:
        with self._unit() as conn:
            conn.execute(
                text(
                    "UPDATE memory.ingestion_runs SET status = 'failed', "
                    "validation_status = 'failed', completed_at = now(), error = :error "
                    "WHERE id = :id"
                ),
                {"id": run.run_id, "error": error[:2000]},
            )


def create_tenant(conn: Connection, slug: str, name: str) -> UUID:
    return conn.execute(
        text("INSERT INTO tenants (slug, name) VALUES (:slug, :name) RETURNING id"),
        {"slug": slug, "name": name},
    ).scalar_one()
