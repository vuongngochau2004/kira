from sqlalchemy.dialects.postgresql import asyncpg

from kira.db.models import Document


def test_a_document_without_legal_metadata_stores_sql_null() -> None:
    # JSON `null` would pass `legal IS NOT NULL` and list an attachment in the legal corpus.
    bind = Document.__table__.c.legal.type.bind_processor(asyncpg.dialect())

    assert bind is None or bind(None) is None
