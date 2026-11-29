"""Pure process diagram computation and host-scoped parent resolution."""

from kira.assistant.diagrams import DiagramGraph, DiagramReference, DiagramResult, outline
from kira.assistant.mcp.builtin import BuiltinServer, bind_builtin
from kira.assistant.registry import Plugin
from kira.assistant.schemas import Part, TurnContext
from kira.capabilities.diagrams.routing import CREATE, GET, diagram_route
from kira.capabilities.services import Services

SERVER = BuiltinServer("diagrams")


async def create_diagram(graph: DiagramGraph, _context: TurnContext) -> Part:
    return Part(
        plugin=CREATE,
        format="text",
        text=outline(graph),
        diagram_result=DiagramResult(kind="diagram", schema_version=1, graph=graph),
    )


async def get_diagram(reference: DiagramReference, context: TurnContext) -> Part:
    if context.scope is None:
        raise PermissionError("No saved diagrams in this turn")
    return Part(
        plugin=GET,
        text="Đã đọc phiên bản sơ đồ đã lưu.",
        context_data=context.scope.load_parent(reference),
    )


def create(_services: Services) -> tuple[Plugin, ...]:
    compute = Plugin(
        CREATE,
        (
            "Vẽ hoặc sửa sơ đồ quy trình theo các bước, quyết định và vòng lặp trong yêu cầu. "
            "Với mô tả đủ trong tin nhắn, gọi trực tiếp, không tra tài liệu. "
            "Với nguồn tài liệu, đọc đủ phạm vi liên quan trước khi vẽ. Khi sửa, tải đúng "
            "phiên bản cha và giữ nguyên các bước, nhánh không thay đổi. "
            "Không tự thêm điều kiện, số liệu hay thời hạn. "
            "Tự đặt title ngắn theo quy trình; không hỏi người dùng đặt tên. "
            "Giữ các bước tác nghiệp và quyết định thành các node riêng, ví dụ Nộp → Duyệt? "
            "Luôn có title, nodes và edges. Mỗi node cần id ngắn như n1, kind step hoặc decision, "
            "và label. Edge dùng id của node trong from/to, không dùng nhãn. "
            "Mỗi bước riêng có một node. Nối các node theo đúng thứ tự. "
            "Gắn label cho từng nhánh và cho cả hai nhánh đi ra từ chính node quyết định. "
            "Ví dụ, đóng gói rồi kiểm tra: n1 đóng gói → n2 kiểm tra. "
            "n2 → n3 giao hàng (đạt), n2 → n4 sửa (không đạt), n4 → n1 đóng gói lại. "
            "Khi một điều kiện yêu cầu làm lại một bước, nối về đúng bước đó."
        ),
        DiagramGraph,
        create_diagram,
        label="Tạo sơ đồ",
        native_name="create_diagram",
        diagram_basis=True,
        route=diagram_route,
    )
    get = Plugin(
        GET,
        (
            "Đọc toàn bộ đồ thị của một phiên bản cha từ danh sách sơ đồ của lượt này. "
            "Ưu tiên phiên bản được chọn. Nếu nhiều sơ đồ hoặc nhánh đều phù hợp, hỏi người dùng."
        ),
        DiagramReference,
        get_diagram,
        label="Đọc sơ đồ đã lưu",
        native_name="get_diagram",
        context_kind="diagram",
    )
    return tuple(bind_builtin(SERVER, plugin, siblings=(compute, get)) for plugin in (compute, get))
