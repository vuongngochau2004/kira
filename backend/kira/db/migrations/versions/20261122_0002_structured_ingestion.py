"""Structured ingestion: document stage and page statistics, chunk section and pages.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-22
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("stage", sa.String(length=20), nullable=True))
    op.add_column("documents", sa.Column("page_count", sa.Integer(), nullable=True))
    op.add_column("documents", sa.Column("ocr_page_count", sa.Integer(), nullable=True))
    op.add_column("documents", sa.Column("parser_version", sa.Integer(), nullable=True))
    op.add_column(
        "document_chunks",
        sa.Column("section", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("document_chunks", sa.Column("page_start", sa.Integer(), nullable=True))
    op.add_column("document_chunks", sa.Column("page_end", sa.Integer(), nullable=True))
    op.create_index(
        "idx_chunk_document_section", "document_chunks", ["document_id", "section"], unique=False
    )


def downgrade() -> None:
    op.drop_index("idx_chunk_document_section", table_name="document_chunks")
    op.drop_column("document_chunks", "page_end")
    op.drop_column("document_chunks", "page_start")
    op.drop_column("document_chunks", "section")
    op.drop_column("documents", "parser_version")
    op.drop_column("documents", "ocr_page_count")
    op.drop_column("documents", "page_count")
    op.drop_column("documents", "stage")
