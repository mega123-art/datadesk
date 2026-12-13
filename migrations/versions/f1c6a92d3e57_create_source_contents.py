"""create source contents

The captured text of a source, kept apart from its metadata so it can be
deleted under retention rules while the record that it existed remains
(blueprint L4705-4708: "a protected content snapshot ... subject to retention").

Revision ID: f1c6a92d3e57
Revises: e5b3c07a9f21
Create Date: 2026-12-13

"""

from collections.abc import Sequence

from alembic import op

revision: str = "f1c6a92d3e57"
down_revision: str | Sequence[str] | None = "e5b3c07a9f21"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE memory.source_contents (
            source_record_id uuid PRIMARY KEY,
            tenant_id        uuid NOT NULL REFERENCES public.tenants,
            content          text NOT NULL,
            created_at       timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, source_record_id)
                REFERENCES memory.source_records (tenant_id, id)
        )
        """
    )
    # Content never changes. Deleting it (a purge) is allowed.
    op.execute(
        "CREATE TRIGGER source_contents_append_only BEFORE UPDATE ON memory.source_contents "
        "FOR EACH ROW EXECUTE FUNCTION public.guard_append_only()"
    )


def downgrade() -> None:
    op.execute("DROP TABLE memory.source_contents")
