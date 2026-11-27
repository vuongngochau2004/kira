from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue

from kira.search.schemas import SearchHit


@dataclass(frozen=True)
class TurnContext:
    user_id: UUID
    conversation_id: UUID | None
    role: str
    history: list[dict[str, str]]
    now: datetime
    document_ids: tuple[UUID, ...] = ()


class ActionPreview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    operation_id: UUID
    expires_at: AwareDatetime
    arguments: dict[str, JsonValue]
    state: Literal["pending", "confirmed", "cancelled", "expired", "uncertain"] = "pending"


class ActionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    arguments: dict[str, JsonValue]


class DisplayPart(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    plugin: str = Field(min_length=1, max_length=64)
    status: Literal["success", "missing", "clarification", "unavailable"] = "success"
    text: str = Field(min_length=1)
    attribution: str | None = None
    action: ActionPreview | None = None


class Part(DisplayPart):
    citations: list[dict] = Field(default_factory=list)
    # Internal evidence for the evaluator and short context for dependent tool calls.
    evidence: list[SearchHit] = Field(default_factory=list, exclude=True)
    summary: str = Field(default="", max_length=900, exclude=True)
