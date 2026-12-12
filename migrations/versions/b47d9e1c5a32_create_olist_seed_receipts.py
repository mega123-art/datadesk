"""create olist seed receipts

One row per loaded CSV: which exact file (by checksum) is in the tables.

Revision ID: b47d9e1c5a32
Revises: 8c1f4a2b9d07
Create Date: 2026-12-12

"""

from collections.abc import Sequence

from alembic import op

revision: str = "b47d9e1c5a32"
down_revision: str | Sequence[str] | None = "8c1f4a2b9d07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE olist.seed_receipts (
            file_name text PRIMARY KEY,
            sha256    text NOT NULL,
            row_count bigint NOT NULL,
            loaded_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE olist.seed_receipts")
