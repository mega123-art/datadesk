"""enable pgvector

Revision ID: 5db0a11de417
Revises:
Create Date: 2026-12-09 03:55:18.628077

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "5db0a11de417"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Enable the pgvector extension (available in the pgvector/pgvector image)."""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    """Remove the extension. Destructive if vector columns exist by then."""
    op.execute("DROP EXTENSION IF EXISTS vector")
