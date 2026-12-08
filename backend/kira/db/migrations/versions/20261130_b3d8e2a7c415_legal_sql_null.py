"""store a document without legal metadata as SQL NULL, not JSON null

Revision ID: b3d8e2a7c415
Revises: 9c4e1f6a2b37
Create Date: 2026-11-30 09:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b3d8e2a7c415"
down_revision: str | None = "9c4e1f6a2b37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE documents SET legal = NULL WHERE jsonb_typeof(legal) = 'null'")


def downgrade() -> None:
    # SQL NULL is the intended value; there is nothing to restore.
    pass
