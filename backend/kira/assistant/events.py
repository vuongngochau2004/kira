"""Events streamed from a chat turn to the SSE layer."""

from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class AnswerEvent:
    """``status``, ``step`` and ``token`` go to the client as they are; ``final`` carries the result.

    ``step``: {index, label, state: running|done|failed, detail} - one tool call; a later event
    with the same index replaces it.

    ``final.data``: ``answer``, ``citations``, ``metadata`` (saved with the message) and ``sources``
    (the ``SearchHit`` list the LLM was given, as dicts once it crossed MCP; used by the evaluation,
    never sent to the client).
    """

    kind: Literal["status", "step", "token", "parts", "final"]
    data: dict[str, Any]
    after_save: bool = False
