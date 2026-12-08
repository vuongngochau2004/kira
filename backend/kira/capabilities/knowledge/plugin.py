from dataclasses import asdict
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kira.assistant.mcp.builtin import BuiltinServer, bind_builtin
from kira.assistant.registry import Plugin
from kira.assistant.schemas import Part, TurnContext
from kira.assistant.sources import SourceRange
from kira.capabilities.knowledge.answer import AnswerQuestion
from kira.capabilities.knowledge.routing import attachment_route
from kira.capabilities.services import Services


class DocumentQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(
        min_length=1, max_length=5000, description="The legal question in Vietnamese"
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
        # Attachments are read with read_document; they have no vectors to search.
        async for event in answers.stream(args.query, context.user_id, context.history):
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
            "Tra cứu kho văn bản pháp luật Việt Nam dùng chung (luật, nghị định, thông tư còn "
            "hiệu lực). Dùng cho mọi câu hỏi về quy định pháp luật, quyền, nghĩa vụ, thủ tục, "
            "thời hạn hoặc mức phạt, kể cả khi cần đối chiếu tệp người dùng đính kèm với luật. "
            "Không dùng để đọc tệp đính kèm. Với câu tiếp nối, dùng lịch sử để xác định nội dung "
            "cần tìm trong lượt này. Giữ nguyên tên luật, số hiệu và năm. "
            "Chỉ gửi phần yêu cầu liên quan đến pháp luật."
        ),
        DocumentQuestion,
        answer,
        label="Tra cứu pháp luật",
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


def create_all(services: Services) -> tuple[Plugin, ...]:
    entries = (
        create_workflow(services.answer),
        Plugin(
            "documents__read_document",
            (
                "Đọc tệp người dùng đính kèm theo thứ tự. Mặc định đọc toàn tài liệu. "
                "Dùng cursor để đọc tiếp cho tới khi có read_ref hoặc có thiếu trang. "
                "Dùng range với unit page (PDF) hoặc block (DOCX/TXT/MD) cho phạm vi rõ ràng. "
                "Nếu nhiều tệp có thể là nguồn và yêu cầu chưa xác định được tệp, hãy hỏi."
            ),
            ReadArguments,
            read_document,
            label="Đọc tài liệu",
            native_name="read_document",
            context_kind="document",
            route=attachment_route,
        ),
    )
    return tuple(bind_builtin(SERVER, tool, siblings=entries) for tool in entries)
