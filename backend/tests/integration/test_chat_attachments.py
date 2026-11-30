"""Migrate an older library and bind chat attachments inside a disposable transaction."""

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


async def test_attachments_bind_once_and_stay_in_their_conversation() -> None:
    engine = create_async_engine(settings.database_url)
    schema = "attachments_test_" + uuid4().hex
    owner, other, first, second, foreign = (uuid4() for _ in range(5))
    chat, other_chat = uuid4(), uuid4()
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
            for conversation in (chat, other_chat):
                await conn.execute(
                    text("INSERT INTO conversations (id,user_id,title) VALUES (:id,:user,'t')"),
                    {"id": conversation, "user": owner},
                )
            async with AsyncSession(
                conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
            ) as session:
                repo = DocumentRepository(session)
                assert await repo.owns_conversation(owner, chat)
                assert not await repo.owns_conversation(other, chat)
                await repo.bind_attachments(owner, chat, [first, foreign])
                assert [doc.id for doc in await repo.conversation_documents(owner, chat)] == [first]
                await repo.bind_attachments(owner, other_chat, [first])  # already bound: no move
                assert set(await repo.get_owned_read_sources(owner, [first, second], chat)) == {
                    first,
                    second,
                }
                assert set(
                    await repo.get_owned_read_sources(owner, [first, second], other_chat)
                ) == {second}
            await conn.run_sync(lambda c: command.downgrade(_alembic_config(c), "0002"))
            assert await conn.scalar(text("SELECT count(*) FROM documents")) == 3
            await conn.rollback()
    finally:
        await engine.dispose()
