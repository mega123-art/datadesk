"""enable pg_textsearch (BM25)

Revision ID: c93a6f0e2d18
Revises: b47d9e1c5a32
Create Date: 2026-12-13

"""

from collections.abc import Sequence

from alembic import op

revision: str = "c93a6f0e2d18"
down_revision: str | Sequence[str] | None = "b47d9e1c5a32"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_textsearch")


def downgrade() -> None:
    op.execute("DROP EXTENSION IF EXISTS pg_textsearch")
