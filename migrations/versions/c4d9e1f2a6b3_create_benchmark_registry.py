"""create the benchmark registry

Task 1.15a (blueprint 7.14 §11, §13 BenchmarkRegistry; decisions in ADR-0003,
"Benchmark").

A benchmark version is recorded once, with its manifest hash and every scenario's
split, content hash, visible half and answer key. Rows are never edited: a changed
scenario or split needs a new version (the seed command refuses otherwise), so results
are always reported against the exact answer key they were measured with.

The visible half (`input`) and the answer key (`answer_key`) are separate columns, so a
runner can read only what the system under test may see (7.14 §11.4). The registry is
platform data, not customer data: no tenant column. Runs create their own tenants.
A family lives in one split by construction: each scenario's split is read from the
manifest's family-to-split mapping (checked by the loader and its tests).

Revision ID: c4d9e1f2a6b3
Revises: b8e3f5a7c214
Create Date: 2026-12-15

"""

from collections.abc import Sequence

from alembic import op

revision: str = "c4d9e1f2a6b3"
down_revision: str | Sequence[str] | None = "b8e3f5a7c214"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = (
    "CREATE SCHEMA eval",
    """
    CREATE TABLE eval.benchmark_versions (
        version        text PRIMARY KEY,
        manifest_hash  text NOT NULL CHECK (manifest_hash ~ '^[0-9a-f]{64}$'),
        splits         jsonb NOT NULL CHECK (jsonb_typeof(splits) = 'object'),
        scenario_count integer NOT NULL CHECK (scenario_count > 0),
        loaded_by      text NOT NULL,
        loaded_at      timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE eval.benchmark_scenarios (
        benchmark_version text NOT NULL REFERENCES eval.benchmark_versions,
        scenario_id       text NOT NULL,
        family            text NOT NULL,
        split             text NOT NULL CHECK (split IN ('dev', 'validation', 'test')),
        content_hash      text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
        path              text NOT NULL,
        input             jsonb NOT NULL CHECK (jsonb_typeof(input) = 'object'),
        answer_key        jsonb NOT NULL CHECK (jsonb_typeof(answer_key) = 'object'),
        PRIMARY KEY (benchmark_version, scenario_id)
    )
    """,
    """
    CREATE TRIGGER benchmark_versions_append_only BEFORE UPDATE ON eval.benchmark_versions
    FOR EACH ROW EXECUTE FUNCTION public.guard_append_only()
    """,
    """
    CREATE TRIGGER benchmark_scenarios_append_only BEFORE UPDATE ON eval.benchmark_scenarios
    FOR EACH ROW EXECUTE FUNCTION public.guard_append_only()
    """,
)

DOWNGRADE = ("DROP SCHEMA eval CASCADE",)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
