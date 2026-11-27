"""Chat request models."""

from uuid import UUID

from pydantic import BaseModel, Field


class ChatStreamRequest(BaseModel):
    """Body of ``POST /chat/stream``."""

    message: str = Field(..., min_length=1, max_length=5000)
    document_ids: list[UUID] = Field(default_factory=list, max_length=10)
    conversation_id: str | None = None


class ConversationCreate(BaseModel):
    """Body of ``POST /chat/conversations``."""

    title: str | None = Field(default="Cuộc trò chuyện mới", max_length=255)
