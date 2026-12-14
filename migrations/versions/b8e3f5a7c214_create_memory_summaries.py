"""create memory summaries

Task 1.12 (blueprint 7.12 §10; decisions in ADR-0003, "Context assembly").

A summary is a derived projection, never truth. One row per summary, with the seven
provenance facts of §10.1: the items it summarises in their numbered order (so a
citation "item 2" always resolves), their underlying sources, when it was generated, the
prompt version and model, its scope and sensitivity (those of its sources, computed by
the store), its coverage, and its disagreements (statements with that stance).

The fingerprint hashes the items, their current statuses and the prompt version: the
same input is summarised once and reused; when any status changes the fingerprint no
longer matches, so a stale summary is never reused. A summary is never edited (the
append-only guard); purging a source deletes every summary that holds its words, found
through source_record_ids.

Revision ID: b8e3f5a7c214
Revises: a7d4e2b91c08
Create Date: 2026-12-15

"""

from collections.abc import Sequence

from alembic import op

revision: str = "b8e3f5a7c214"
down_revision: str | Sequence[str] | None = "a7d4e2b91c08"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = (
    """
    CREATE TABLE memory.memory_summaries (
        id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id         uuid NOT NULL REFERENCES public.tenants,
        fingerprint       text NOT NULL CHECK (fingerprint ~ '^[0-9a-f]{64}$'),
        summary_version   text NOT NULL,
        model             text,
        statements        jsonb NOT NULL
                          CHECK (jsonb_typeof(statements) = 'array'
                                 AND jsonb_array_length(statements) > 0),
        source_items      jsonb NOT NULL
                          CHECK (jsonb_typeof(source_items) = 'array'
                                 AND jsonb_array_length(source_items) > 0),
        source_record_ids uuid[] NOT NULL,
        required_scopes   text[] NOT NULL CHECK (cardinality(required_scopes) > 0),
        max_sensitivity   text NOT NULL CHECK (max_sensitivity IN (
                              'ordinary', 'confidential', 'restricted', 'highly_sensitive')),
        coverage_notes    jsonb NOT NULL DEFAULT '[]'
                          CHECK (jsonb_typeof(coverage_notes) = 'array'),
        generated_at      timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, fingerprint),
        UNIQUE (tenant_id, id)
    )
    """,
    # Purge: find every summary holding a source's words.
    """
    CREATE INDEX memory_summaries_sources_idx ON memory.memory_summaries
        USING gin (source_record_ids)
    """,
    """
    CREATE TRIGGER memory_summaries_append_only BEFORE UPDATE ON memory.memory_summaries
    FOR EACH ROW EXECUTE FUNCTION public.guard_append_only()
    """,
)

DOWNGRADE = ("DROP TABLE memory.memory_summaries",)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
