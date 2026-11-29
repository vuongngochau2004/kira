"""Prepare a preview on the host. An executor is never a model-callable tool."""

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from kira.assistant.actions.repository import lock_action_message, update_preview
from kira.assistant.registry import Plugin, Registry
from kira.assistant.schemas import ActionDecision, ActionPreview, Part, TurnContext
from kira.db.models import Message

logger = logging.getLogger(__name__)


def prepare_action(plugin: Plugin, args: BaseModel, part: Part, now: datetime) -> Part:
    if part.action is not None:
        raise ValueError("Only the chat host can create an action preview")
    if plugin.effect != "prepare" or part.status != "success":
        return part
    preview = ActionPreview(
        operation_id=uuid4(),
        expires_at=now + timedelta(minutes=15),
        arguments=args.model_dump(mode="json", by_alias=True),
    )
    return part.model_copy(update={"action": preview})


class DecisionError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _same_arguments(left: dict, right: dict) -> bool:
    # JSON equality distinguishes booleans from numbers and includes every approved field.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False
    )


def _find(message: Message | None, operation_id: UUID) -> tuple[int, str, ActionPreview]:
    for index, part in enumerate(message.meta_data.get("parts", []) if message else []):
        action = part.get("action") or {}
        if action.get("operation_id") == str(operation_id):
            return index, part["plugin"], ActionPreview.model_validate(action)
    raise DecisionError(404, "Không tìm thấy bản nháp này.")


async def _record(
    db: AsyncSession, message: Message, index: int, preview: ActionPreview, state: str
) -> ActionPreview:
    updated = preview.model_copy(update={"state": state})
    update_preview(message, index, updated)
    await db.commit()
    return updated


async def _execute(
    plugin: Plugin, args: BaseModel, context: TurnContext, preview: ActionPreview
) -> Literal["confirmed", "expired", "uncertain"]:
    # The transaction retains the row lock until this bounded provider operation finishes.
    # An earlier transaction durably marked the attempt uncertain, even if this process dies.
    try:
        async with asyncio.timeout(15):
            if plugin.reconcile:
                outcome = await plugin.reconcile(args, context, preview.operation_id)
                if outcome == "completed":
                    return "confirmed"
                if outcome != "not_sent":
                    return "uncertain"
            if datetime.now(UTC) >= preview.expires_at:
                # A lost acknowledgement may describe an effect which already happened.
                return "expired" if plugin.reconcile else "uncertain"
            assert plugin.execute is not None
            await plugin.execute(args, context, preview.operation_id)
    except Exception as exc:
        logger.warning("Action provider %s returned %s", plugin.name, type(exc).__name__)
        return "uncertain"
    return "confirmed"


async def decide_action(
    registry: Registry,
    db: AsyncSession,
    user_id: UUID,
    conversation_id: UUID,
    message_id: UUID,
    operation_id: UUID,
    decision: Literal["confirm", "cancel"],
    snapshot: ActionDecision,
) -> ActionPreview:
    while True:
        message, role = await lock_action_message(db, user_id, conversation_id, message_id)
        index, name, preview = _find(message, operation_id)
        if not _same_arguments(snapshot.arguments, preview.arguments):
            if preview.state == "pending":
                await _record(db, message, index, preview, "cancelled")
            raise DecisionError(409, "Nội dung đã thay đổi. Hãy tạo bản nháp mới.")
        if decision == "cancel" and preview.state in {"pending", "cancelled"}:
            return await _record(db, message, index, preview, "cancelled")
        plugin = registry.authorized(role).get(name)
        if not plugin or plugin.effect != "prepare":
            raise DecisionError(403, "Bạn không có quyền thực hiện hành động này.")
        if preview.state == "confirmed" and decision == "confirm":
            return preview
        if preview.state == "expired":
            raise DecisionError(410, "Bản nháp đã hết hạn.")
        if decision != "confirm" or preview.state not in {"pending", "uncertain"}:
            raise DecisionError(409, "Bản nháp không còn chờ xác nhận.")
        try:
            args = plugin.arguments.model_validate(preview.arguments)
        except ValidationError:
            raise DecisionError(
                409, "Định dạng bản nháp đã thay đổi. Hãy tạo bản nháp mới."
            ) from None
        if not _same_arguments(args.model_dump(mode="json", by_alias=True), preview.arguments):
            raise DecisionError(409, "Định dạng bản nháp đã thay đổi. Hãy tạo bản nháp mới.")
        now = datetime.now(UTC)
        if preview.state == "pending":
            if now >= preview.expires_at:
                await _record(db, message, index, preview, "expired")
                raise DecisionError(410, "Bản nháp đã hết hạn.")
            await _record(db, message, index, preview, "uncertain")
            continue
        context = TurnContext(user_id, conversation_id, role, [], now)
        state = await _execute(plugin, args, context, preview)
        result = await _record(db, message, index, preview, state)
        if state == "uncertain":
            raise DecisionError(503, "Chưa xác định được kết quả thực hiện. Hãy kiểm tra lại.")
        if state == "expired":
            raise DecisionError(410, "Bản nháp đã hết hạn.")
        return result
