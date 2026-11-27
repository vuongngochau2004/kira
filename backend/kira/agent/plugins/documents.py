from pydantic import BaseModel, ConfigDict, Field

from kira.agent.registry import Plugin, Services
from kira.agent.schemas import Part, TurnContext


class DocumentQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(
        min_length=1, max_length=5000, description="The internal document question in Vietnamese"
    )


def create(services: Services) -> Plugin:
    async def answer(args: DocumentQuestion, context: TurnContext) -> Part:
        async for event in services.answer.stream(
            args.query, context.user_id, context.history, document_ids=context.document_ids
        ):
            if event.kind == "final":
                data = event.data
                return Part(
                    plugin="documents",
                    status="success" if data["citations"] else "missing",
                    text=data["answer"]
                    if data["citations"] or not data["sources"]
                    else "Chưa đủ trích dẫn để xác nhận câu trả lời trong tài liệu.",
                    citations=data["citations"],
                    evidence=data["sources"],
                    summary=data["answer"][:900] if data["citations"] else "",
                )
        raise RuntimeError("Document workflow ended without an answer")

    return Plugin(
        "documents",
        (
            "Dùng ngay để tìm bằng chứng trong toàn bộ thư viện của người dùng. Thư viện gồm "
            "cả văn bản công khai đã tải lên và tài liệu nội bộ. Với câu hỏi về tổ chức cụ thể, "
            "quyết định, quy chế, thủ tục, thời hạn, người phụ trách, lịch công tác hoặc thông tin "
            "liên hệ, hãy tìm trước khi trả lời hoặc hỏi lại. Tên tệp là tùy chọn: chỉ cần nội dung "
            "câu hỏi. Với câu tiếp nối, dùng lịch sử để xác định nội dung cần tìm trong lượt này. "
            "Giữ nguyên tên, mã văn bản và năm. Chỉ gửi phần yêu cầu liên quan đến tài liệu."
        ),
        DocumentQuestion,
        answer,
        label="Tra cứu tài liệu",
    )
