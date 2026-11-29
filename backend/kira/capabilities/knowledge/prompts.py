"""Prompts for the answer workflow. Kept short and explicit for small self-hosted models."""

from kira.capabilities.knowledge.search.schemas import SearchHit

ANSWER_SYSTEM = (
    "Bạn là trợ lý tra cứu tài liệu nội bộ của một cơ quan. "
    "Chỉ trả lời dựa trên các NGUỒN trong tin nhắn của người dùng, không dùng kiến thức bên ngoài. "
    "Sau mỗi ý lấy từ nguồn, ghi số của nguồn trong ngoặc vuông, ví dụ [1] hoặc [1][3]. "
    "Nếu các nguồn không có thông tin để trả lời, hãy nói rõ là tài liệu không có thông tin đó. "
    "Trả lời bằng tiếng Việt, ngắn gọn, đúng trọng tâm."
)

REWRITE_SYSTEM = (
    "Viết lại câu hỏi cuối cùng của người dùng thành một câu hỏi độc lập, đầy đủ ý, "
    "dựa vào cuộc trò chuyện trước đó. Chỉ trả về câu hỏi đã viết lại, không giải thích."
)


def source_label(number: int, hit: SearchHit) -> str:
    parts = [hit.filename]
    if hit.heading_path:
        parts.append(" > ".join(hit.heading_path))
    label = f"[{number}] " + " — ".join(parts)
    if hit.page_start:
        pages = (
            str(hit.page_start)
            if hit.page_end in (None, hit.page_start)
            else f"{hit.page_start}-{hit.page_end}"
        )
        label += f" (trang {pages})"
    return label


def answer_user_message(question: str, sources: list[SearchHit]) -> str:
    blocks = [f"{source_label(n, hit)}\n{hit.text}" for n, hit in enumerate(sources, start=1)]
    return "NGUỒN:\n\n" + "\n\n".join(blocks) + f"\n\nCÂU HỎI: {question}"


def rewrite_user_message(history: list[dict[str, str]], question: str) -> str:
    lines = [
        f"{'Người dùng' if turn['role'] == 'user' else 'Trợ lý'}: {turn['content']}"
        for turn in history
    ]
    return "CUỘC TRÒ CHUYỆN:\n" + "\n".join(lines) + f"\n\nCÂU HỎI CUỐI: {question}"
