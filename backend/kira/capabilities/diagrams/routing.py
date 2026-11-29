"""Guide high-confidence diagram requests on smaller local models."""

import json
import re
from collections.abc import Callable

CREATE = "diagrams__create_diagram"
GET = "diagrams__get_diagram"
# The knowledge capability's ordered-reading tools, named as the model sees them.
READ = "documents__read_document"
FIND = "documents__find_documents"

_DRAW = re.compile(
    r"\b(vẽ|lập|tạo|dựng|draw|create)\b.*\b(sơ đồ|lưu đồ|quy trình|flowchart)\b", re.S
)
_EDIT = re.compile(r"\b(sửa|chỉnh|thêm|chèn|bỏ|đổi|revise|insert|add|update)\b")
_CONTENT = re.compile(r":|→|\b(rồi|sau đó|nếu|trước khi|then|if|first)\b")
_DOCUMENT_SOURCE = re.compile(
    r"\b(từ|trong|theo|dựa trên|dựa vào|from|based on|in) "
    r"(?:cái |bản |the )?(tài liệu|tệp|hồ sơ|file|attachment|document)\b"
    r"|\b(đã chọn|được chọn|đính kèm|attached|selected file)\b"
)
_LIBRARY = re.compile(r"\b(công ty|cơ quan|thư viện|nội bộ|company|library)\b")
_IGNORE = re.compile(r"bỏ qua (tệp|tài liệu|file)|ignore (the )?(attachment|file)")
_NO_DRAW = re.compile(
    r"\b(đừng|không|không cần|không muốn|chưa cần|cách|how to|do not|don.t) (vẽ|tạo|lập|draw|create)\b"
)


def diagram_route(
    question: str, context: str, available: dict[str, str]
) -> tuple[str | None, Callable[[list[dict]], tuple[str | None, str]] | None]:
    if CREATE not in available:
        return None, None
    data = json.loads(context) if context else {}
    selected = data.get("selected_documents") or []
    parents = data.get("saved_diagrams") or []
    text = question.casefold()
    draw = bool(_DRAW.search(text) and not _NO_DRAW.search(text))
    from_source = bool(_DOCUMENT_SOURCE.search(text) and not _IGNORE.search(text))
    inline = bool(_CONTENT.search(text) and not from_source)
    edit = bool(
        _EDIT.search(text) and (data.get("selected_parent") or (not draw and "sơ đồ" in text))
    )
    first = None
    clear_reference = any(phrase in text for phrase in ("lúc nãy", "vừa", "sơ đồ đó", "sơ đồ này"))
    if len(parents) == 1 and parents[0].get("title"):
        clear_reference |= parents[0]["title"].casefold() in text
    if edit and (
        data.get("selected_parent")
        or len(parents) == 1
        and clear_reference
        and not data.get("more_saved_diagrams")
    ):
        first = GET
    elif draw and inline:
        first = CREATE
    elif draw and len(selected) == 1 and from_source:
        first = READ
    elif draw and not selected and (from_source or _LIBRARY.search(text)):
        first = FIND

    if first not in available:
        first = None
    if not (draw or edit):
        return first, None

    def next_step(messages: list[dict]) -> tuple[str | None, str]:
        name, receipt = _last_receipt(messages)
        context_result = receipt.get("context")
        if name == FIND and isinstance(context_result, dict):
            files = context_result.get("documents", [])
            if len(files) == 1:
                return READ, "Đã xác định đúng một tệp. Gọi công cụ đọc với document_id trả về."
            return (
                None,
                "Chọn nguồn theo thông tin yêu cầu; nếu còn nhiều bản phù hợp, hỏi người dùng.",
            )
        if name == READ and isinstance(context_result, dict):
            return _after_read(context_result, messages, len(selected), first)
        if name == GET and isinstance(context_result, dict) and context_result.get("version_id"):
            requires_source = bool(selected and from_source)
            return None if requires_source else CREATE, (
                "Đã có đồ thị cha. Đọc nguồn mới trước nếu người dùng yêu cầu. "
                "Khi vẽ, dùng graph đã sửa, basis.kind=revision và "
                "basis.parent_version_id bằng version_id trong kết quả."
            )
        if name == CREATE and receipt.get("status") in {"invalid_arguments", "clarification"}:
            previous_attempts = sum(
                call["function"]["name"] == f"mcp__kira__{CREATE}"
                for message in messages
                if message["role"] == "assistant"
                for call in message.get("tool_calls", [])
            )
            if previous_attempts < 2:
                return CREATE, (
                    "Sửa trường nêu trong lỗi. Cần title và mọi node có id, kind, label. "
                    "from/to dùng id. Nối tất cả các bước. Hai nhánh có điều kiện xuất phát từ cùng node decision."
                )
            return None, "Nếu chưa sửa được sơ đồ, nêu hạn chế và trả dàn ý khi có đủ dữ liệu."
        return None, ""

    return first, next_step


def _last_receipt(messages: list[dict]) -> tuple[str | None, dict]:
    if not messages or messages[-1]["role"] != "tool":
        return None, {}
    tool = messages[-1]
    name = next(
        (
            call["function"]["name"].removeprefix("mcp__kira__")
            for message in reversed(messages[:-1])
            if message["role"] == "assistant"
            for call in message.get("tool_calls", [])
            if call["id"] == tool.get("tool_call_id")
        ),
        None,
    )
    try:
        receipt = json.loads(tool["content"])
    except (TypeError, ValueError):
        receipt = {}
    return name, receipt if isinstance(receipt, dict) else {}


def _after_read(
    result: dict, messages: list[dict], selected_count: int, first: str | None
) -> tuple[str | None, str]:
    if result.get("missing_page_count") or result.get("reason"):
        return None, "Nguồn chưa đọc đủ. Nêu trang hoặc phần còn thiếu. Chưa vẽ sơ đồ hoàn chỉnh."
    if result.get("next_cursor"):
        return READ, "Còn nội dung. Gọi lại công cụ đọc với duy nhất trường cursor từ next_cursor."
    if result.get("read_ref"):
        discovered_one = any(
            name == FIND and len((reply.get("context") or {}).get("documents", [])) == 1
            for index, item in enumerate(messages[:-1], 1)
            if item["role"] == "tool"
            for name, reply in [_last_receipt(messages[:index])]
        )
        forced = CREATE if (first == READ and selected_count == 1) or discovered_one else None
        return forced, (
            "Nguồn đã đọc đủ, read_ref là mã xác nhận. Nếu đủ các nguồn được yêu cầu, "
            "gọi công cụ vẽ, dùng basis.kind=documents và basis.reads=[read_ref]. "
            "Giữ nguyên điều kiện và nhánh từ nội dung đã đọc."
        )
    return None, ""
