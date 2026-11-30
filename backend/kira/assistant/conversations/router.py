"""Chat HTTP endpoints: conversation CRUD and the streaming answer endpoint."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from kira.assistant.actions.service import DecisionError, decide_action
from kira.assistant.conversations.messages import attachment_metadata
from kira.assistant.conversations.repository import (
    DEFAULT_TITLE,
    create_conversation,
    get_conversation,
    get_conversation_messages,
    list_conversations,
    soft_delete_conversation,
)
from kira.assistant.conversations.schemas import ChatStreamRequest, ConversationCreate
from kira.assistant.conversations.sse import replay_events, stream_chat_events
from kira.assistant.conversations.turns import (
    DiagramNotFoundError,
    TurnConflictError,
    public_metadata,
    saved_turn,
    turn_key,
)
from kira.assistant.errors import ContextUnavailableError
from kira.assistant.registry import Registry
from kira.assistant.schemas import ActionDecision, ActionPreview
from kira.auth.dependencies import get_current_user
from kira.auth.rate_limit import limit_user_requests
from kira.constants import (
    ERR_CONVERSATION_NOT_FOUND,
)
from kira.db.models import User
from kira.db.session import get_session
from kira.deps import agent_registry, chat_service, chat_turn_scope, delete_document_service

router = APIRouter()
limit_chat_request = limit_user_requests("chat", maximum=60, window_seconds=60)


@router.post("/stream")
async def chat_stream(
    request: ChatStreamRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
    _: None = Depends(limit_chat_request),
):
    """Answer one question over SSE."""
    user_id = current_user.id
    key = turn_key(user_id, request)
    try:
        replay = await saved_turn(db, user_id, key) if key else None
    except TurnConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if replay is not None:
        return _chat_response(replay_events(replay))

    conversation_id = request.conversation_id
    if conversation_id and not await get_conversation(conversation_id, user_id, db):
        raise HTTPException(status_code=404, detail=ERR_CONVERSATION_NOT_FOUND)
    try:
        scope = await chat_turn_scope(
            db, user_id, conversation_id, request.document_ids, request.diagram_parent
        )
    except DiagramNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Phiên bản sơ đồ không khả dụng.") from exc
    except ContextUnavailableError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _chat_response(
        stream_chat_events(
            request.message,
            user_id,
            conversation_id,
            db,
            chat_service(current_user.role, conversation_id),
            scope=scope,
            key=key,
            attachments=attachment_metadata(scope.selected_documents, request.document_ids),
        )
    )


def _chat_response(events) -> StreamingResponse:
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations")
async def get_conversations_list(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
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
        title=data.title or DEFAULT_TITLE,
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
            "metadata": public_metadata(msg.meta_data),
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

    if not await soft_delete_conversation(conv.id, db):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=ERR_CONVERSATION_NOT_FOUND
        )
    await delete_document_service(db).delete_attachments(current_user.id, conv.id)

    return {"status": "success", "message": "Conversation deleted successfully"}


@router.post(
    "/conversations/{conversation_id}/messages/{message_id}/actions/{operation_id}/{decision}"
)
async def decide_saved_action(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    operation_id: uuid.UUID,
    decision: Literal["confirm", "cancel"],
    snapshot: ActionDecision,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
    registry: Registry = Depends(agent_registry),
) -> ActionPreview:
    try:
        return await decide_action(
            registry,
            db,
            current_user.id,
            conversation_id,
            message_id,
            operation_id,
            decision,
            snapshot,
        )
    except DecisionError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
