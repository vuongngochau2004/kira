"""Guide questions about one attached file on smaller local models."""

import json
import re
from collections.abc import Callable

READ = "documents__read_document"

_IGNORE = re.compile(r"bỏ qua (tệp|tài liệu|file)|ignore (the )?(attachment|file)")
# Drawing a process from the file has its own route, which also guides the later steps.
_DRAW = re.compile(
    r"\b(vẽ|lập|tạo|dựng|draw|create)\b.*\b(sơ đồ|lưu đồ|quy trình|flowchart)\b", re.S
)


def _then_free_choice(messages: list[dict]) -> tuple[str | None, str]:
    return None, ""


def attachment_route(
    question: str, context: str, available: dict[str, str]
) -> tuple[str | None, Callable[[list[dict]], tuple[str | None, str]] | None]:
    """Read the single selected file first, as the first and only offered tool.

    Without a next-step callback the transport sends only a named tool_choice, which the local
    Gemma template ignores: the model then searches the legal corpus or fakes the call as text.
    """
    text = question.casefold()
    if READ not in available or _IGNORE.search(text) or _DRAW.search(text):
        return None, None
    selected = (json.loads(context) if context else {}).get("selected_documents") or []
    return (READ, _then_free_choice) if len(selected) == 1 else (None, None)
