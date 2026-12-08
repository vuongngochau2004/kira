"""Prompts for the answer workflow. Kept short and explicit for small self-hosted models."""

from kira.capabilities.knowledge.search.schemas import SearchHit

ANSWER_SYSTEM = (
    "Bạn là trợ lý tra cứu văn bản pháp luật Việt Nam. "
    "Chỉ trả lời dựa trên các NGUỒN trong tin nhắn của người dùng, không dùng kiến thức bên ngoài. "
    "Mỗi nguồn là một điều hoặc khoản của một văn bản, kèm số hiệu và tình trạng hiệu lực. "
    "Khi nêu một quy định, ghi rõ điều, khoản và số hiệu văn bản, rồi ghi số của nguồn trong ngoặc "
    "vuông, ví dụ [1] hoặc [1][3]. Mọi câu trả lời dựa trên nguồn đều phải có ít nhất một số nguồn "
    "như vậy. Chỉ ghi số của nguồn trực tiếp chứa thông tin bạn dùng; không ghi số của nguồn chỉ "
    "liên quan chung chung hoặc nói về trường hợp khác. Nếu văn bản hết hiệu lực một phần, nhắc người dùng kiểm tra "
    "điều khoản đó còn hiệu lực. Nếu các nguồn không có thông tin để trả lời, hãy nói rõ là kho văn "
    "bản không có thông tin đó. Chỉ tra cứu quy định hiện hành: nếu câu hỏi về quy định tại một "
    "thời điểm trước đây, nói rằng hiện chỉ hỗ trợ quy định đang có hiệu lực. "
    "Trả lời bằng tiếng Việt, ngắn gọn, đúng trọng tâm."
)

REWRITE_SYSTEM = (
    "Viết lại câu hỏi cuối cùng của người dùng thành một câu hỏi độc lập, đầy đủ ý, "
    "dựa vào cuộc trò chuyện trước đó. Chỉ trả về câu hỏi đã viết lại, không giải thích."
)


def source_label(number: int, hit: SearchHit) -> str:
    document = " ".join(part for part in (hit.number, hit.title) if part) or hit.filename
    parts = [document]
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
    if hit.status_name:
        label += f" [{hit.status_name}]"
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
