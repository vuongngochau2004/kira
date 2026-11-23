import uuid
from unittest.mock import AsyncMock, MagicMock

from kira.chat.repository import create_message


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
