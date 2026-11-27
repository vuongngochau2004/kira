"""Migrate an older library and exercise atomic moves inside a disposable transaction."""

from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.schema import CreateSchema

from kira.config import settings
from kira.db.migrate import _alembic_config
from kira.db.models import Document
from kira.documents.repository import DocumentRepository
from kira.documents.schemas import DocumentConflictError, DocumentNotFoundError

pytestmark = pytest.mark.integration


async def test_existing_library_migration_and_owned_folder_moves() -> None:
    engine = create_async_engine(settings.database_url)
    schema = "library_test_" + uuid4().hex
    owner, other, first, second, foreign = (uuid4() for _ in range(5))
    try:
        async with engine.connect() as conn:
            await conn.begin()
            await conn.execute(CreateSchema(schema))
            await conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            await conn.run_sync(lambda c: command.upgrade(_alembic_config(c), "0002"))
            for user in (owner, other):
                await conn.execute(
                    text(
                        "INSERT INTO users (id,email,hashed_password,full_name) "
                        "VALUES (:id,:email,'test','User')"
                    ),
                    {"id": user, "email": f"{user}@example.test"},
                )
            for doc, user in ((first, owner), (second, owner), (foreign, other)):
                await conn.execute(
                    text(
                        "INSERT INTO documents (id,user_id,filename,file_type,file_size,storage_path,status) "
                        "VALUES (:id,:user,'record.txt','txt',10,'test','completed')"
                    ),
                    {"id": doc, "user": user},
                )
            await conn.run_sync(lambda c: command.upgrade(_alembic_config(c), "head"))
            async with AsyncSession(
                conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
            ) as session:
                repo = DocumentRepository(session)
                documents, total = await repo.list_documents(owner)
                assert total == 2 and all(doc.folder_id is None for doc in documents)
                folder = (await repo.create_folder(owner, "Dự án")).id
                other_folder = (await repo.create_folder(other, "Dự án")).id
                with pytest.raises(DocumentConflictError):
                    await repo.create_folder(owner, "Dự án")
                assert [row.id for row in await repo.list_folders(owner)] == [folder]
                assert await repo.all_ready(owner, (first, second))
                assert not await repo.all_ready(owner, (first, foreign))
                with pytest.raises(DocumentNotFoundError):
                    await repo.move_documents(owner, {first, foreign}, folder)
                with pytest.raises(DocumentNotFoundError):
                    await repo.move_documents(owner, {first}, other_folder)
                assert (
                    await session.scalar(select(Document.folder_id).where(Document.id == first))
                    is None
                )
                await repo.move_documents(owner, {first, second}, folder)
                assert set(
                    await session.scalars(select(Document.id).where(Document.folder_id == folder))
                ) == {first, second}
                await repo.move_documents(owner, {first}, None)
                assert (
                    await session.scalar(select(Document.folder_id).where(Document.id == first))
                    is None
                )
            await conn.run_sync(lambda c: command.downgrade(_alembic_config(c), "0002"))
            assert await conn.scalar(text("SELECT count(*) FROM documents")) == 3
            await conn.rollback()
    finally:
        await engine.dispose()
