from dataclasses import asdict
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kira.assistant.mcp.builtin import BuiltinServer, bind_builtin
from kira.assistant.registry import Plugin
from kira.assistant.schemas import Part, TurnContext
from kira.assistant.sources import SourceRange
from kira.capabilities.knowledge.answer import AnswerQuestion
from kira.capabilities.knowledge.documents.reading import ReadUnavailableError
from kira.capabilities.services import Services


class DocumentQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(
        min_length=1, max_length=5000, description="The internal document question in Vietnamese"
    )


def _encode(part: Part, include_host_context: bool) -> dict:
    result = {"answer": part.text, "status": part.status, "citations": part.citations}
    if include_host_context:
        result.update(sources=[asdict(source) for source in part.evidence], summary=part.summary)
    return result


def _decode(plugin_name: str, content: dict) -> Part:
    return Part(
        plugin=plugin_name,
        status=content["status"],
        text=content["answer"],
        citations=content["citations"],
        evidence=content["sources"],
        summary=content["summary"],
    )


SERVER = BuiltinServer("documents", _encode, _decode)


def create_workflow(answers: AnswerQuestion) -> Plugin:
    async def answer(args: DocumentQuestion, context: TurnContext) -> Part:
        scope = context.scope
        selected = scope.selected_documents if scope is not None else {}
        if (
            scope
            and selected
            and set(await scope.lookup_documents(list(selected))) != set(selected)
        ):
            raise ReadUnavailableError("Không thể đọc tài liệu đã chọn.")
        events = (
            answers.stream(
                args.query, context.user_id, context.history, document_ids=list(selected)
            )
            if selected
            else answers.stream(args.query, context.user_id, context.history)
        )
        async for event in events:
            if event.kind == "final":
                if (
                    scope
                    and selected
                    and set(await scope.lookup_documents(list(selected))) != set(selected)
                ):
                    raise ReadUnavailableError("Không thể đọc tài liệu đã chọn.")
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
        native_name="ask_documents",
        private_results=True,
    )


def create(services: Services) -> Plugin:
    return bind_builtin(SERVER, create_workflow(services.answer))


class ReadArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: UUID | None = None
    range: SourceRange | None = None
    cursor: UUID | None = None

    @model_validator(mode="after")
    def cursor_is_standalone(self) -> "ReadArguments":
        if self.cursor and (self.document_id or self.range):
            raise ValueError("Use only the continuation cursor on the next read")
        return self


async def read_document(args: ReadArguments, context: TurnContext) -> Part:
    if context.scope is None:
        raise PermissionError("No document scope")
    return Part(
        plugin="documents__read_document",
        text="Đã đọc một phần nội dung theo thứ tự.",
        context_data=await context.scope.read(args.document_id, args.range, args.cursor),
    )


async def find_documents(args: DocumentQuestion, context: TurnContext) -> Part:
    if context.scope is None:
        raise PermissionError("No document scope")
    result = await context.scope.discover(args.query)
    return Part(
        plugin="documents__find_documents",
        status="success" if result["documents"] else "missing",
        text="Đã kiểm tra các tài liệu phù hợp trong thư viện.",
        context_data=result,
    )


def create_all(services: Services) -> tuple[Plugin, ...]:
    entries = (
        create_workflow(services.answer),
        Plugin(
            "documents__read_document",
            (
                "Đọc tài liệu được chọn hoặc tìm thấy theo thứ tự. Mặc định đọc toàn tài liệu. "
                "Dùng cursor để đọc tiếp cho tới khi có read_ref hoặc có thiếu trang. "
                "Dùng range với unit page (PDF) hoặc block (DOCX/TXT/MD) cho phạm vi rõ ràng. "
                "Nếu nhiều tệp có thể là nguồn và yêu cầu chưa xác định được tệp, hãy hỏi."
            ),
            ReadArguments,
            read_document,
            label="Đọc tài liệu",
            native_name="read_document",
            context_kind="document",
        ),
        Plugin(
            "documents__find_documents",
            (
                "Tìm tệp trong thư viện khi cần vẽ quy trình từ tài liệu chưa được chọn. "
                "Sau khi xác định đúng tệp, gọi công cụ đọc theo thứ tự. "
                "Nếu nhiều phiên bản hợp lý có thể đổi nội dung, hỏi người dùng chọn phiên bản."
            ),
            DocumentQuestion,
            find_documents,
            label="Tìm tài liệu",
            native_name="find_documents",
            context_kind="document_search",
        ),
    )
    return tuple(bind_builtin(SERVER, tool, siblings=entries) for tool in entries)
