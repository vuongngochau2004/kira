"""shared legal corpus metadata on documents

Revision ID: 9c4e1f6a2b37
Revises: 7a1c2e4b9d10
Create Date: 2026-11-29 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9c4e1f6a2b37"
down_revision: str | None = "7a1c2e4b9d10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "documents", sa.Column("legal", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.create_index(
        "uq_document_vbpl_id",
        "documents",
        [sa.text("(legal->>'vbpl_id')")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND legal ? 'vbpl_id'"),
    )


def downgrade() -> None:
    op.drop_index("uq_document_vbpl_id", table_name="documents")
    op.drop_column("documents", "legal")
