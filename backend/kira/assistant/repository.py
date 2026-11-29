"""Lock saved action previews in their owning conversation before changing their state."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kira.assistant.schemas import ActionPreview
from kira.db.models import Conversation, Message, User


async def lock_action_message(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, message_id: UUID
):
    # Serialize drafts and decisions on the same conversation. Read today's account/role here,
    # including on recovery after an earlier request lost the provider's acknowledgement.
    owner = await db.scalar(
        select(User.role)
        .join(Conversation, Conversation.user_id == User.id)
        .where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.deleted_at.is_(None),
            User.is_active.is_(True),
            User.deleted_at.is_(None),
        )
        .with_for_update(of=(Conversation, User))
    )
    if owner is None:
        return None, None
    message = await db.scalar(
        select(Message)
        .join(Conversation)
        .where(
            Message.id == message_id,
            Message.conversation_id == conversation_id,
            Conversation.user_id == user_id,
            Message.role == "assistant",
        )
        .with_for_update(of=Message)
        .execution_options(populate_existing=True)
    )
    return message, owner


def update_preview(message: Message, index: int, preview: ActionPreview) -> None:
    metadata = message.meta_data
    parts = list(metadata["parts"])
    parts[index] = {**parts[index], "action": preview.model_dump(mode="json")}
    message.meta_data = {**metadata, "parts": parts}


async def supersede_previews(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, plugin_names: set[str]
) -> None:
    for name in sorted(plugin_names):
        pending = {"parts": [{"plugin": name, "action": {"state": "pending"}}]}
        messages = await db.scalars(
            select(Message)
            .join(Conversation)
            .where(
                Message.conversation_id == conversation_id,
                Conversation.user_id == user_id,
                Message.role == "assistant",
                Message.meta_data.contains(pending),
            )
            .with_for_update(of=Message)
            .execution_options(populate_existing=True)
        )
        for message in messages:
            for index, part in enumerate(message.meta_data["parts"]):
                action = part.get("action") or {}
                if part["plugin"] == name and action.get("state") == "pending":
                    preview = ActionPreview.model_validate(action)
                    update_preview(
                        message, index, preview.model_copy(update={"state": "cancelled"})
                    )
