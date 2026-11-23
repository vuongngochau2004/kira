"""Server-Sent Events for one chat turn.

Every event is ``data: {"type": ..., "data": ...}``. Types, in order:
``status`` {stage: searching|generating} -> ``token`` {text}* -> ``citations`` {citations} ->
``done`` {conversation_id, message_id}; or ``error`` {message} instead of the last two.
The turn is saved only after the answer completed; a failure or a client disconnect saves nothing.
"""

import json
import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from kira.chat.answer import AnswerQuestion
from kira.chat.messages import load_conversation_history, save_streamed_messages

logger = logging.getLogger(__name__)

ERROR_MESSAGE = "Không thể tạo câu trả lời lúc này. Vui lòng thử lại."


def _event(kind: str, data: dict[str, Any]) -> str:
    return f"data: {json.dumps({'type': kind, 'data': data}, ensure_ascii=False)}\n\n"


async def stream_chat_events(
    question: str,
    user_id: UUID,
    conversation_id: UUID | None,
    db: AsyncSession,
    answer: AnswerQuestion,
) -> AsyncIterator[str]:
    history = (
        await load_conversation_history(conversation_id, user_id, db) if conversation_id else []
    )
    final: dict[str, Any] | None = None
    try:
        async for event in answer.stream(question, user_id, history):
            if event.kind == "final":
                final = event.data
                yield _event("citations", {"citations": final["citations"]})
            else:
                yield _event(event.kind, event.data)
        if final is None:
            raise RuntimeError("answer workflow ended without a result")
        saved_conversation, message_id = await save_streamed_messages(
            conversation_id,
            user_id,
            question,
            [final["answer"]],
            final["citations"],
            final["metadata"],
            db,
        )
    except Exception:
        logger.exception("Chat turn failed for user %s", user_id)
        yield _event("error", {"message": ERROR_MESSAGE})
        return
    yield _event(
        "done", {"conversation_id": str(saved_conversation), "message_id": str(message_id)}
    )
