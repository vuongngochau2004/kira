"""SQLAlchemy persistence operations for chat conversations."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from kira.agent.schemas import DisplayPart
from kira.db.models import Conversation, Message, utc_now

DEFAULT_TITLE = "Cuộc trò chuyện mới"


async def create_conversation(
    user_id: UUID,
    title: str,
    db: AsyncSession,
    *,
    commit: bool = True,
) -> Any:
    """Create a new conversation."""
    conv = Conversation(
        user_id=user_id,
        title=title,
        message_count=0,
    )
    db.add(conv)
    if commit:
        await db.commit()
    else:
        await db.flush()
    await db.refresh(conv)
    return conv


async def create_message(
    conversation_id: UUID,
    role: str,
    content: str,
    db: AsyncSession,
    sources: list | None = None,
    token_count: int | None = None,
    metadata: dict | None = None,
    *,
    commit: bool = True,
) -> Any:
    """Create a message and update conversation counters."""
    validated_metadata = {}
    if metadata and isinstance(metadata, dict):
        allowed_keys = {"search_query", "sources", "uncited"}  # written by chat/answer.py
        validated_metadata = {
            key: value
            for key, value in metadata.items()
            if key in allowed_keys and isinstance(value, (str, int, float, list, dict, bool))
        }

        if metadata.get("parts_version") == 1 and isinstance(metadata.get("parts"), list):
            parts = [DisplayPart.model_validate(item) for item in metadata["parts"]]
            if "\n\n".join(p.text for p in parts) != content:
                raise ValueError("Saved answer parts must match the canonical message")
            validated_metadata.update(
                parts_version=1, parts=[p.model_dump(mode="json") for p in parts]
            )

    msg = Message(
        conversation_id=conversation_id,
        role=role,
        content=content,
        sources=sources or [],
        token_count=token_count,
        meta_data=validated_metadata,
    )
    db.add(msg)

    await db.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(
            message_count=Conversation.message_count + 1,
            last_message_at=utc_now(),
        )
    )
    if commit:
        await db.commit()
    else:
        await db.flush()
    await db.refresh(msg)
    return msg


async def get_conversation_messages(
    conversation_id: UUID,
    db: AsyncSession,
) -> list[Any]:
    """Get all messages in a conversation."""
    result = await db.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at)
    )
    return list(result.scalars().all())


async def get_recent_owned_messages(
    conversation_id: UUID,
    user_id: UUID,
    db: AsyncSession,
    limit: int = 8,
) -> list[Message]:
    """Return recent saved turns only when the conversation belongs to the user."""
    result = await db.execute(
        select(Message)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(
            Message.conversation_id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.deleted_at.is_(None),
            Message.role.in_(("user", "assistant")),
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(limit)
    )
    return list(reversed(result.scalars().all()))


async def list_conversations(
    user_id: UUID,
    db: AsyncSession,
    limit: int = 50,
    offset: int = 0,
    search: str | None = None,
) -> tuple[list[Conversation], int]:
    """List conversations owned by a user."""
    filters = [Conversation.user_id == user_id, Conversation.deleted_at.is_(None)]
    if search:
        escaped = search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        if escaped:
            filters.append(Conversation.title.ilike(f"%{escaped}%", escape="\\"))

    count_query = select(func.count()).select_from(Conversation).where(*filters)
    total_result = await db.execute(count_query)
    total = total_result.scalar_one()

    result = await db.execute(
        select(Conversation)
        .where(*filters)
        .order_by(
            Conversation.last_message_at.desc().nulls_last(),
            Conversation.created_at.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars().all()), total


async def get_conversation(
    conversation_id: UUID,
    user_id: UUID,
    db: AsyncSession,
) -> Any | None:
    """Get a user-owned conversation by ID."""
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.deleted_at.is_(None),
        )
    )
    return result.scalar_one_or_none()


__all__ = [
    "create_conversation",
    "create_message",
    "get_conversation",
    "get_conversation_messages",
    "get_recent_owned_messages",
    "list_conversations",
]


async def soft_delete_conversation(conversation_id: UUID, db: AsyncSession) -> bool:
    """Set ``deleted_at``; False when the conversation is already gone."""
    result = await db.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id, Conversation.deleted_at.is_(None))
        .values(deleted_at=utc_now())
        .returning(Conversation.id)
    )
    await db.commit()
    return result.scalar_one_or_none() is not None


async def title_new_conversation(conversation_id: UUID, title: str, db: AsyncSession) -> None:
    """Name a conversation after its first question, unless the user named it."""
    await db.execute(
        update(Conversation)
        .where(
            Conversation.id == conversation_id,
            Conversation.message_count == 0,
            Conversation.title == DEFAULT_TITLE,
        )
        .values(title=title[:100])
    )
