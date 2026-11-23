"""Chat HTTP endpoints: conversation CRUD and the streaming answer endpoint."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from kira.auth.dependencies import get_current_user
from kira.auth.rate_limit import limit_user_requests
from kira.chat.repository import (
    create_conversation,
    get_conversation,
    get_conversation_messages,
    list_conversations,
)
from kira.chat.schemas import ChatStreamRequest, ConversationCreate
from kira.chat.sse import stream_chat_events
from kira.constants import (
    DEFAULT_CONVERSATION_LIMIT,
    DEFAULT_OFFSET,
    ERR_CONVERSATION_NOT_FOUND,
)
from kira.db.models import User
from kira.db.queries import soft_delete_conversation
from kira.db.session import get_session
from kira.deps import answer_service

router = APIRouter()
limit_chat_request = limit_user_requests("chat", maximum=60, window_seconds=60)


@router.post("/stream")
async def chat_stream(
    request: ChatStreamRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
    _: None = Depends(limit_chat_request),
):
    """Answer one question over SSE (event types in ``chat/sse.py``)."""
    conversation_id = None
    if request.conversation_id:
        conversation = await get_conversation(
            conversation_id=uuid.UUID(request.conversation_id), user_id=current_user.id, db=db
        )
        if not conversation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=ERR_CONVERSATION_NOT_FOUND
            )
        conversation_id = conversation.id

    return StreamingResponse(
        stream_chat_events(request.message, current_user.id, conversation_id, db, answer_service()),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations")
async def get_conversations_list(
    limit: int = Query(default=DEFAULT_CONVERSATION_LIMIT, ge=1, le=100),
    offset: int = Query(default=DEFAULT_OFFSET, ge=0),
    search: str | None = Query(default=None, max_length=200),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """List user's conversations."""
    conversations, total = await list_conversations(
        user_id=current_user.id,
        limit=limit,
        offset=offset,
        search=search,
        db=db,
    )

    return {
        "conversations": [
            {
                "id": str(conv.id),
                "title": conv.title,
                "message_count": conv.message_count,
                "last_message_at": conv.last_message_at.isoformat()
                if conv.last_message_at
                else None,
                "created_at": conv.created_at.isoformat(),
            }
            for conv in conversations
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
async def create_new_conversation(
    data: ConversationCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Create a new conversation."""
    conv = await create_conversation(
        user_id=current_user.id,
        title=data.title or "Cuộc trò chuyện mới",
        db=db,
    )

    return {
        "id": str(conv.id),
        "title": conv.title,
        "message_count": conv.message_count,
        "created_at": conv.created_at.isoformat(),
    }


@router.get("/conversations/{conversation_id}")
async def get_conversation_detail(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Get conversation with messages."""
    conv = await get_conversation(
        conversation_id=uuid.UUID(conversation_id),
        user_id=current_user.id,
        db=db,
    )

    if not conv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERR_CONVERSATION_NOT_FOUND,
        )

    messages = await get_conversation_messages(conv.id, db=db)

    resolved_messages = [
        {
            "id": str(msg.id),
            "role": msg.role,
            "content": msg.content,
            "sources": msg.sources,
            "metadata": msg.meta_data or {},
            "created_at": msg.created_at.isoformat(),
        }
        for msg in messages
    ]

    return {
        "id": str(conv.id),
        "title": conv.title,
        "message_count": conv.message_count,
        "messages": resolved_messages,
    }


@router.delete("/conversations/{conversation_id}")
async def delete_conversation_endpoint(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Delete a conversation (soft delete)."""
    conv = await get_conversation(
        conversation_id=uuid.UUID(conversation_id),
        user_id=current_user.id,
        db=db,
    )
    if not conv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERR_CONVERSATION_NOT_FOUND,
        )

    success = await soft_delete_conversation(conv.id, db)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete conversation",
        )

    return {"status": "success", "message": "Conversation deleted successfully"}
