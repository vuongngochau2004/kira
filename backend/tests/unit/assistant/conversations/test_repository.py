import uuid
from unittest.mock import AsyncMock, MagicMock

from kira.assistant.conversations.repository import create_message


async def test_answer_metadata_is_stored_and_unknown_keys_are_dropped() -> None:
    session = AsyncMock()
    session.add = MagicMock()

    message = await create_message(
        conversation_id=uuid.uuid4(),
        role="assistant",
        content="Ba ngày [1].",
        db=session,
        sources=[{"number": 1}],
        metadata={"search_query": "thời hạn", "sources": 2, "uncited": False, "secret": "x"},
        commit=False,
    )

    assert message.meta_data == {"search_query": "thời hạn", "sources": 2, "uncited": False}
    assert message.sources == [{"number": 1}]


async def test_soft_delete_conversation_writes_naive_utc() -> None:
    """Columns are TIMESTAMP WITHOUT TIME ZONE: an aware datetime made asyncpg reject the delete."""
    from kira.assistant.conversations.repository import soft_delete_conversation

    session = AsyncMock()
    session.execute.return_value = MagicMock(
        scalar_one_or_none=MagicMock(return_value=uuid.uuid4())
    )

    assert await soft_delete_conversation(uuid.uuid4(), session) is True

    params = session.execute.await_args.args[0].compile().params
    assert params["deleted_at"].tzinfo is None
    session.commit.assert_awaited_once()


async def test_a_new_conversation_is_titled_after_its_first_question_only() -> None:
    from kira.assistant.conversations.repository import DEFAULT_TITLE, title_new_conversation

    session = AsyncMock()
    await title_new_conversation(uuid.uuid4(), "Q" * 150, session)

    statement = session.execute.await_args.args[0]
    params = statement.compile().params
    assert params["title"] == "Q" * 100
    assert DEFAULT_TITLE in params.values() and 0 in params.values()  # untitled and still empty
