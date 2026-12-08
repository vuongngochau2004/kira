"""Server-Sent Events for one chat turn.

Every event is ``data: {"type": ..., "data": ...}``. Types, in order:
``status`` {stage: searching|generating|tool, label?} and ``step`` {index, label, state, detail}
(one tool call; a later event with the same index replaces it) -> ``token`` {text}* ->
optional ``parts`` {version, parts} -> ``citations`` {citations} ->
``done`` {conversation_id, message_id}; or ``error`` {message} instead of the last two.
The turn is saved only after the answer completed; a failure or a client disconnect saves nothing.
"""

import json
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from kira.assistant.conversations.messages import load_conversation_history, save_streamed_messages
from kira.assistant.conversations.turns import (
    TurnConflictError,
    TurnKey,
    is_message_pk_conflict,
    saved_turn,
)
from kira.assistant.scope import TurnScope
from kira.assistant.service import AgentChat
from kira.db.models import Message

logger = logging.getLogger(__name__)

ERROR_MESSAGE = "Không thể tạo câu trả lời lúc này. Vui lòng thử lại."


def _event(kind: str, data: dict[str, Any]) -> str:
    return f"data: {json.dumps({'type': kind, 'data': data}, ensure_ascii=False)}\n\n"


def _completed_events(
    answer: str, metadata: dict, citations: list, conversation_id: UUID, message_id: UUID
) -> list[str]:
    frames = [_event("token", {"text": answer})]
    version = metadata.get("parts_version")
    if version in (1, 2) and isinstance(metadata.get("parts"), list):
        frames.append(_event("parts", {"version": version, "parts": metadata["parts"]}))
    frames.append(_event("citations", {"citations": citations}))
    frames.append(_done(conversation_id, message_id))
    return frames


def _done(conversation_id: UUID, message_id: UUID) -> str:
    return _event("done", {"conversation_id": str(conversation_id), "message_id": str(message_id)})


async def replay_events(message: Message) -> AsyncIterator[str]:
    for event in _completed_events(
        message.content,
        message.meta_data or {},
        list(message.sources or []),
        message.conversation_id,
        message.id,
    ):
        yield event


async def stream_chat_events(
    question: str,
    user_id: UUID,
    conversation_id: UUID | None,
    db: AsyncSession,
    answer: AgentChat,
    *,
    scope: TurnScope | None = None,
    key: TurnKey | None = None,
    attachments: list[dict] | None = None,
) -> AsyncIterator[str]:
    history = (
        scope.history
        if scope and scope.history is not None
        else (
            await load_conversation_history(conversation_id, user_id, db) if conversation_id else []
        )
    )
    final: dict[str, Any] | None = None
    wait_for_save = key is not None
    try:
        agent_events = (
            answer.stream(question, user_id, history, scope=scope)
            if scope is not None
            else answer.stream(question, user_id, history)
        )
        async with aclosing(agent_events) as events:
            async for event in events:
                wait_for_save |= event.after_save
                if event.kind == "final":
                    final = event.data
                    if not wait_for_save:
                        yield _event("citations", {"citations": final["citations"]})
                elif not wait_for_save or event.kind in ("status", "step"):
                    yield _event(event.kind, event.data)
        if final is None:
            raise RuntimeError("answer workflow ended without a result")
        metadata = final["metadata"].copy()
        if scope and scope.exposed_private:
            metadata["managed_private_context"] = True
        if key is not None:
            metadata["turn_digest"] = key.digest
        try:
            saved_conversation, message_id = await save_streamed_messages(
                conversation_id,
                user_id,
                question,
                [final["answer"]],
                final["citations"],
                metadata,
                db,
                **({"message_id": key.message_id} if key is not None else {}),
                **({"user_metadata": {"attachments": attachments}} if attachments else {}),
            )
        except IntegrityError as exc:
            if key is None or not is_message_pk_conflict(exc):
                raise
            await db.rollback()
            winner = await saved_turn(db, user_id, key)
            if winner is None:
                raise
            async for frame in replay_events(winner):
                yield frame
            return
    except TurnConflictError as exc:
        yield _event("error", {"message": str(exc), "status": 409})
        return
    except Exception as exc:
        logger.warning("Chat turn failed for user %s (%s)", user_id, type(exc).__name__)
        yield _event("error", {"message": ERROR_MESSAGE})
        return
    if wait_for_save:
        for frame in _completed_events(
            final["answer"], metadata, final["citations"], saved_conversation, message_id
        ):
            yield frame
    else:
        yield _done(saved_conversation, message_id)
