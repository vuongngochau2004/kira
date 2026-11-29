"""Events streamed from a chat turn to the SSE layer."""

from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class AnswerEvent:
    """``status`` and ``token`` go to the client as they are; ``final`` carries the checked result.

    ``final.data``: ``answer``, ``citations``, ``metadata`` (saved with the message) and ``sources``
    (the ``SearchHit`` list the LLM was given, as dicts once it crossed MCP; used by the evaluation,
    never sent to the client).
    """

    kind: Literal["status", "token", "parts", "final"]
    data: dict[str, Any]
    after_save: bool = False
