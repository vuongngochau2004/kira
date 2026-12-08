"""chat attachments replace the personal library folders

Revision ID: 7a1c2e4b9d10
Revises: 5e3bffc37e5f
Create Date: 2026-11-29 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7a1c2e4b9d10"
down_revision: str | None = "5e3bffc37e5f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("fk_documents_folder", "documents", type_="foreignkey")
    op.drop_column("documents", "folder_id")
    op.drop_table("document_folders")
    op.add_column("documents", sa.Column("conversation_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_documents_conversation", "documents", "conversations", ["conversation_id"], ["id"]
    )
    op.create_index("ix_documents_conversation_id", "documents", ["conversation_id"])


def downgrade() -> None:
    op.drop_index("ix_documents_conversation_id", table_name="documents")
    op.drop_constraint("fk_documents_conversation", "documents", type_="foreignkey")
    op.drop_column("documents", "conversation_id")
    op.create_table(
        "document_folders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "name", name="uq_document_folder_name"),
    )
    op.add_column("documents", sa.Column("folder_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_documents_folder", "documents", "document_folders", ["folder_id"], ["id"]
    )
