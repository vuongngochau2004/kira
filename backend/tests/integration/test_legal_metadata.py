"""Merging legal metadata must leave the loaded document readable in async code (no lazy reload)."""

from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.schema import CreateSchema

from kira.capabilities.knowledge.documents.repository import DocumentRepository
from kira.config import settings
from kira.db.migrate import _alembic_config

pytestmark = pytest.mark.integration


async def test_loaded_document_keeps_its_legal_metadata_after_a_merge() -> None:
    engine = create_async_engine(settings.database_url)
    schema = "legal_merge_test_" + uuid4().hex
    owner, document_id = uuid4(), uuid4()
    try:
        async with engine.connect() as conn:
            await conn.begin()
            await conn.execute(CreateSchema(schema))
            await conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            await conn.run_sync(lambda c: command.upgrade(_alembic_config(c), "head"))
            await conn.execute(
                text(
                    "INSERT INTO users (id,email,hashed_password,full_name) "
                    "VALUES (:id,:email,'test','User')"
                ),
                {"id": owner, "email": f"{owner}@example.test"},
            )
            await conn.execute(
                text(
                    "INSERT INTO documents "
                    "(id,user_id,filename,file_type,file_size,storage_path,status,legal) "
                    "VALUES (:id,:user,'45/2019/QH14.html','html',10,'test','processing',"
                    "CAST(:legal AS JSONB))"
                ),
                {"id": document_id, "user": owner, "legal": '{"number": "45/2019/QH14"}'},
            )
            async with AsyncSession(
                conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
            ) as session:
                repo = DocumentRepository(session)
                document = await repo.get_document(document_id=document_id, user_id=owner)

                merged = await repo.update_legal(document_id, {"parser_warnings": []})

                assert merged == {"number": "45/2019/QH14", "parser_warnings": []}
                # Indexing reads this attribute in plain (sync) code after the merge.
                assert document.legal["number"] == "45/2019/QH14"
            await conn.rollback()
    finally:
        await engine.dispose()
