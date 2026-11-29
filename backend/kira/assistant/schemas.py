from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue

from kira.assistant.diagrams import DiagramResult, SavedDiagram

if TYPE_CHECKING:
    from kira.assistant.scope import TurnScope


@dataclass(frozen=True)
class TurnContext:
    user_id: UUID
    conversation_id: UUID | None
    role: str
    history: list[dict[str, str]]
    now: datetime
    scope: TurnScope | None = None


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
    format: Literal["text", "markdown"] = "markdown"
    attribution: str | None = None
    action: ActionPreview | None = None
    diagram: SavedDiagram | None = None


class Part(DisplayPart):
    diagram_result: DiagramResult | None = Field(default=None, exclude=True)
    context_data: dict | None = Field(default=None, exclude=True)
    citations: list[dict] = Field(default_factory=list)
    # Capability-specific evidence read by the evaluator (document Q&A: SearchHit), and short
    # context for dependent tool calls.
    evidence: list[Any] = Field(default_factory=list, exclude=True)
    summary: str = Field(default="", max_length=900, exclude=True)
