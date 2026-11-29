"""Completed request receipts and owned diagram references."""

import hashlib
import json
from collections.abc import Collection
from dataclasses import dataclass
from uuid import UUID, uuid5

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from kira.assistant.conversations.repository import get_owned_assistant, get_recent_diagram_messages
from kira.assistant.conversations.schemas import ChatStreamRequest
from kira.assistant.diagrams import DiagramReference, SavedDiagram
from kira.db.models import Message

TURN_NAMESPACE = UUID("08157f3e-f4b2-491f-8d21-ea7310331031")
CANDIDATE_LIMIT = 8


@dataclass(frozen=True)
class TurnKey:
    message_id: UUID
    digest: str


class TurnConflictError(ValueError):
    """The requested turn key already belongs to a different request."""


class DiagramNotFoundError(ValueError):
    """The exact version does not exist in this conversation."""


def turn_key(user_id: UUID, request: ChatStreamRequest) -> TurnKey | None:
    if request.client_turn_id is None:
        return None
    body = request.model_dump(mode="json", exclude={"client_turn_id"})
    body["document_ids"] = sorted(set(body["document_ids"]))
    encoded = json.dumps(body, sort_keys=True, ensure_ascii=False).encode()
    return TurnKey(
        uuid5(TURN_NAMESPACE, f"{user_id}:{request.client_turn_id}"),
        hashlib.sha256(encoded).hexdigest(),
    )


async def saved_turn(db: AsyncSession, user_id: UUID, key: TurnKey) -> Message | None:
    message = await get_owned_assistant(key.message_id, user_id, db)
    if message is not None and (message.meta_data or {}).get("turn_digest") != key.digest:
        raise TurnConflictError("Mã lượt gửi đã được dùng cho một yêu cầu khác.")
    return message


def is_message_pk_conflict(exc: IntegrityError) -> bool:
    cause = exc.orig.__cause__
    return (
        getattr(exc.orig, "sqlstate", None) == "23505"
        and getattr(cause, "constraint_name", None) == "messages_pkey"
    )


def public_metadata(metadata: dict | None) -> dict:
    return {
        key: value
        for key, value in (metadata or {}).items()
        if key not in {"turn_digest", "managed_private_context"}
    }


def _saved_diagrams(message: Message) -> list[SavedDiagram]:
    metadata = message.meta_data or {}
    if metadata.get("parts_version") != 2:
        return []
    diagrams = []
    for part in metadata.get("parts", []):
        if isinstance(part, dict) and part.get("status") == "success" and part.get("diagram"):
            try:
                diagrams.append(SavedDiagram.model_validate(part["diagram"]))
            except ValidationError:
                continue
    return diagrams


async def diagram_candidates(
    db: AsyncSession,
    user_id: UUID,
    conversation_id: UUID,
    selected: DiagramReference | None,
) -> tuple[dict[UUID, tuple[UUID, SavedDiagram]], bool]:
    if selected:
        message = await get_owned_assistant(
            selected.message_id, user_id, db, conversation_id=conversation_id
        )
        for diagram in _saved_diagrams(message) if message else []:
            if diagram.version_id == selected.version_id:
                return {diagram.version_id: (selected.message_id, diagram)}, False
        raise DiagramNotFoundError
    messages = await get_recent_diagram_messages(conversation_id, user_id, db, CANDIDATE_LIMIT + 1)
    candidates = [
        (diagram.version_id, (message.id, diagram))
        for message in messages
        for diagram in reversed(_saved_diagrams(message))
    ]
    return dict(candidates[:CANDIDATE_LIMIT]), len(candidates) > CANDIDATE_LIMIT


def contains_managed_history(messages: list[Message], private_plugins: Collection[str]) -> bool:
    for message in messages:
        metadata = message.meta_data or {}
        if (
            message.sources
            or metadata.get("managed_private_context")
            or any(
                isinstance(part, dict) and part.get("plugin") in private_plugins
                for part in metadata.get("parts", [])
            )
        ):
            return True
    return False
