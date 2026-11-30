"""Conversation and message persistence for chat requests (load history, save turns)."""

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from kira.assistant.actions.repository import supersede_previews
from kira.assistant.conversations.history import bound_history
from kira.assistant.conversations.repository import (
    create_conversation,
    create_message,
    get_conversation,
    get_recent_owned_messages,
    title_new_conversation,
)
from kira.db.models import Document, Message

logger = logging.getLogger(__name__)


async def load_conversation_history(
    conversation_id: uuid.UUID | None,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> list[dict[str, str]]:
    """Load bounded text history for callers that do not supply a turn snapshot."""
    if not conversation_id:
        return []
    try:
        return message_history(await get_recent_owned_messages(conversation_id, user_id, db=db))
    except Exception:
        logger.warning("Failed to load conversation history", exc_info=True)
        return []


def message_history(messages: list[Message]) -> list[dict[str, str]]:
    return [
        dict(turn)
        for turn in bound_history([{"role": msg.role, "content": msg.content} for msg in messages])
    ]


def attachment_metadata(documents: dict[uuid.UUID, Document], ids: list[uuid.UUID]) -> list[dict]:
    """The files sent with a question, saved on it so the conversation shows them again."""
    return [
        {"id": str(key), "filename": documents[key].filename, "file_type": documents[key].file_type}
        for key in dict.fromkeys(ids)
        if key in documents
    ]


async def ensure_conversation_exists(
    conversation_id: uuid.UUID | None,
    user_id: uuid.UUID,
    query: str,
    db: AsyncSession,
    *,
    commit: bool = True,
) -> uuid.UUID:
    """Ensure conversation exists, create if needed.

    Args:
        conversation_id: Existing conversation UUID or None
        user_id: User ID
        query: Query string for title
        db: Database session

    Returns:
        Conversation UUID (existing or newly created)
    """
    if conversation_id:
        return conversation_id

    conv = await create_conversation(
        user_id=user_id,
        title=query[:100],
        db=db,
        commit=commit,
    )
    return conv.id


async def save_streamed_messages(
    conversation_id: uuid.UUID | None,
    user_id: uuid.UUID,
    query: str,
    full_content: list[str],
    citations: list,
    metadata: dict | None,
    db: AsyncSession,
    *,
    message_id: uuid.UUID | None = None,
    user_metadata: dict | None = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    """Save user and assistant messages from streaming session.

    Args:
        conversation_id: Conversation UUID (may be None if new conversation)
        user_id: User ID (for ensuring conversation exists)
        query: Original user query
        full_content: List of content chunks
        citations: List of citation dicts
        metadata: Message metadata or None
        db: Database session

    Returns:
        Tuple of conversation UUID and created message UUID
    """
    if conversation_id is not None and not await get_conversation(
        conversation_id, user_id, db, lock=True
    ):
        raise ValueError("Conversation no longer available")

    # Ensure conversation exists
    conv_id = await ensure_conversation_exists(conversation_id, user_id, query, db, commit=False)
    await title_new_conversation(conv_id, query, db)

    # Save user message
    await create_message(
        conversation_id=conv_id,
        role="user",
        content=query,
        metadata=user_metadata,
        db=db,
        commit=False,
    )

    content_str = "".join(full_content)

    # A replacement draft invalidates the earlier preview of that capability in this conversation.
    plugins = {p["plugin"] for p in (metadata or {}).get("parts", []) if p.get("action")}
    if plugins:
        await supersede_previews(db, user_id, conv_id, plugins)

    # Save assistant message with metadata
    msg = await create_message(
        conversation_id=conv_id,
        role="assistant",
        content=content_str,
        sources=citations,
        metadata=metadata,
        db=db,
        commit=False,
        message_id=message_id,
    )
    await db.commit()
    return conv_id, msg.id
