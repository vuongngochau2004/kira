"""Only host-generated previews can reach an explicit authenticated decision."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from pydantic import BaseModel

from kira.assistant.actions.service import prepare_action
from kira.assistant.registry import Plugin, Registry
from kira.assistant.schemas import Part


class Invitation(BaseModel):
    recipients: list[str]
    scheduled: str
    body: str


def test_host_binds_the_exact_invitation_and_generates_fresh_operation_ids():
    plugin = Plugin(
        "invitation",
        "Preview invitation",
        Invitation,
        AsyncMock(),
        effect="prepare",
        execute=AsyncMock(),
        idempotent=True,
    )
    Registry([plugin])
    now = datetime(2026, 11, 27, tzinfo=UTC)
    args = Invitation(recipients=["guest@example.test"], scheduled="13:00 UTC", body="Review")
    result = Part(plugin="invitation", text="Bản nháp")
    preview = prepare_action(plugin, args, result, now).action
    second = prepare_action(plugin, args, result, now).action
    assert isinstance(preview.operation_id, UUID)
    assert second.operation_id != preview.operation_id
    assert preview.arguments == args.model_dump()
    assert preview.state == "pending" and now < preview.expires_at <= now + timedelta(hours=1)
    plugin.execute.assert_not_awaited()
    with pytest.raises(ValueError):
        prepare_action(plugin, args, result.model_copy(update={"action": preview}), now)
