"""personal document folders

Revision ID: 5e3bffc37e5f
Revises: 0002
Create Date: 2026-11-27 17:14:24.524704
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5e3bffc37e5f"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "document_folders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "name", name="uq_document_folder_name"),
    )
    op.add_column("documents", sa.Column("folder_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_documents_folder", "documents", "document_folders", ["folder_id"], ["id"]
    )


def downgrade() -> None:
    op.drop_constraint("fk_documents_folder", "documents", type_="foreignkey")
    op.drop_column("documents", "folder_id")
    op.drop_table("document_folders")
