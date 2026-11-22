"""Bound saved conversation history to a request budget."""

from typing import TypedDict


class ConversationTurn(TypedDict):
    """One saved, user-owned conversational turn."""

    role: str
    content: str


def bound_history(
    history: list[ConversationTurn] | list[dict[str, str]] | None,
    *,
    max_turns: int = 8,
    max_chars: int = 4000,
) -> list[ConversationTurn]:
    """Keep recent saved user/assistant text within an explicit request budget."""
    if not history or max_turns <= 0 or max_chars <= 0:
        return []

    result: list[ConversationTurn] = []
    remaining = max_chars
    per_turn = max(1, max_chars // max_turns)
    for raw in reversed(history):
        if len(result) >= max_turns or remaining <= 0:
            break
        role = raw.get("role")
        content = raw.get("content")
        if role not in {"user", "assistant"} or not isinstance(content, str):
            continue
        content = content.strip()
        if not content:
            continue
        clipped = content[: min(remaining, per_turn)]
        result.append({"role": role, "content": clipped})
        remaining -= len(clipped)
    return list(reversed(result))
