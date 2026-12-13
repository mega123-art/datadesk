"""add source chunks and retrieval traces

Task 1.10 (blueprint 7.12; decisions in ADR-0003, task 1.10 section).

1. Source chunks. Raw source text becomes searchable (7.12 §3.1, §4: lexical search
   finds "the decision document"). A long source is split into chunks, so one source
   may now have many search projections: chunk_index tells them apart, and
   chunk_start / chunk_end locate the chunk in the source (characters [start, end)),
   the same way evidence locators do. Chunk columns are immutable: the existing
   append-only guard protects every column it does not list.

2. Retrieval traces (7.12 §14). One row per retrieval: settings, counts, rejection
   reasons and the selected item ids with why they were chosen. No content: no
   question text (only its hash), no statements, no excerpts, so a trace never leaks
   and never stands in the way of deleting private content.

Revision ID: a7d4e2b91c08
Revises: f1c6a92d3e57
Create Date: 2026-12-14

"""

from collections.abc import Sequence

from alembic import op

revision: str = "a7d4e2b91c08"
down_revision: str | Sequence[str] | None = "f1c6a92d3e57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = (
    # ── 1. Chunks of source text ─────────────────────────────────────────────
    """
    ALTER TABLE memory.search_projections
        ADD COLUMN chunk_index integer CHECK (chunk_index >= 0),
        ADD COLUMN chunk_start integer CHECK (chunk_start >= 0),
        ADD COLUMN chunk_end   integer,
        ADD CONSTRAINT search_projections_chunk_only_for_sources
            CHECK ((source_record_id IS NOT NULL) = (chunk_index IS NOT NULL)),
        ADD CONSTRAINT search_projections_chunk_location
            CHECK ((chunk_index IS NULL) = (chunk_start IS NULL)
                   AND (chunk_index IS NULL) = (chunk_end IS NULL)
                   AND chunk_end > chunk_start)
    """,
    # One current projection per item, per chunk, per representation and model.
    "DROP INDEX memory.search_projections_one_current_idx",
    """
    CREATE UNIQUE INDEX search_projections_one_current_idx ON memory.search_projections (
        coalesce(claim_version_id, source_record_id, metric_version_id),
        coalesce(chunk_index, -1), representation_version, coalesce(embedding_model, ''))
        WHERE projection_state = 'current'
    """,
    # Joins from a projection back to what it represents.
    "CREATE INDEX search_projections_claim_idx ON memory.search_projections (claim_version_id)",
    "CREATE INDEX search_projections_metric_idx ON memory.search_projections (metric_version_id)",
    "CREATE INDEX search_projections_source_idx ON memory.search_projections (source_record_id)",
    # ── 2. Retrieval traces ──────────────────────────────────────────────────
    """
    CREATE TABLE memory.retrieval_traces (
        id                         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id                  uuid NOT NULL REFERENCES public.tenants,
        requested_by               text NOT NULL,
        question_hash              text NOT NULL CHECK (question_hash ~ '^[0-9a-f]{64}$'),
        retrieval_version          text NOT NULL,
        interpreter_model          text,
        interpreter_prompt_version text,
        embedding_model            text,
        rerank_model               text,
        settings                   jsonb NOT NULL CHECK (jsonb_typeof(settings) = 'object'),
        counts                     jsonb NOT NULL CHECK (jsonb_typeof(counts) = 'object'),
        selected                   jsonb NOT NULL CHECK (jsonb_typeof(selected) = 'array'),
        status                     text NOT NULL CHECK (status IN ('succeeded', 'failed')),
        error                      text,
        duration_ms                integer CHECK (duration_ms >= 0),
        created_at                 timestamptz NOT NULL DEFAULT now(),
        CHECK ((status = 'failed') = (error IS NOT NULL)),
        UNIQUE (tenant_id, id)
    )
    """,
    "CREATE INDEX retrieval_traces_tenant_time_idx ON memory.retrieval_traces (tenant_id, created_at)",
    # A trace is a record of what happened: never edited. Deleting (retention) is allowed.
    """
    CREATE TRIGGER retrieval_traces_append_only BEFORE UPDATE ON memory.retrieval_traces
    FOR EACH ROW EXECUTE FUNCTION public.guard_append_only()
    """,
)

DOWNGRADE = (
    "DROP TABLE memory.retrieval_traces",
    "DROP INDEX memory.search_projections_source_idx",
    "DROP INDEX memory.search_projections_metric_idx",
    "DROP INDEX memory.search_projections_claim_idx",
    "DROP INDEX memory.search_projections_one_current_idx",
    # Chunk rows cannot survive the old one-per-source rule.
    "DELETE FROM memory.search_projections WHERE chunk_index IS NOT NULL",
    """
    ALTER TABLE memory.search_projections
        DROP CONSTRAINT search_projections_chunk_location,
        DROP CONSTRAINT search_projections_chunk_only_for_sources,
        DROP COLUMN chunk_end,
        DROP COLUMN chunk_start,
        DROP COLUMN chunk_index
    """,
    """
    CREATE UNIQUE INDEX search_projections_one_current_idx ON memory.search_projections (
        coalesce(claim_version_id, source_record_id, metric_version_id),
        representation_version, coalesce(embedding_model, ''))
        WHERE projection_state = 'current'
    """,
)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
