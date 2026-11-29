import pytest
from pydantic import ValidationError

from kira.assistant.diagrams import DiagramGraph, outline

APPROVAL = {
    "title": "Duyệt đề nghị",
    "nodes": [
        {"id": "submit", "label": "Nộp đề nghị", "kind": "step"},
        {"id": "review", "label": "Duyệt?", "kind": "decision"},
        {"id": "record", "label": "Ghi nhận", "kind": "step"},
    ],
    "edges": [
        {"from": "submit", "to": "review"},
        {"from": "review", "to": "record", "label": "Đồng ý"},
        {"from": "review", "to": "submit", "label": "Yêu cầu sửa"},
    ],
}


def test_graph_preserves_vietnamese_conditions_and_rework():
    graph = DiagramGraph.model_validate(APPROVAL)
    assert graph.model_dump(by_alias=True, exclude_none=True) == APPROVAL
    assert "Yêu cầu sửa" in outline(graph)


@pytest.mark.parametrize(
    "graph",
    [
        APPROVAL | {"nodes": [APPROVAL["nodes"][0]] * 2},
        APPROVAL | {"edges": [{"from": "submit", "to": "absent"}]},
        APPROVAL | {"edges": [{"from": "review", "to": "review", "label": "Lặp"}]},
        APPROVAL | {"edges": APPROVAL["edges"][:2]},
        APPROVAL | {"edges": [{"from": "review", "to": "record"}, APPROVAL["edges"][-1]]},
    ],
)
def test_invalid_graph_has_no_normalized_result(graph):
    with pytest.raises(ValidationError):
        DiagramGraph.model_validate(graph)


async def test_native_diagram_is_admitted_only_after_full_read():
    from datetime import UTC, datetime
    from uuid import uuid4

    from kira.assistant.registry import Registry
    from kira.assistant.scope import TurnScope
    from kira.assistant.service import AgentChat
    from kira.capabilities.diagrams import plugin as diagrams
    from kira.capabilities.knowledge import plugin as documents
    from kira.capabilities.knowledge.documents.ingestion.model import (
        Block,
        BlockKind,
        DocumentModel,
        Page,
    )
    from kira.capabilities.knowledge.documents.reading import (
        PinnedReadings,
        StoredReading,
        ensure_readable,
    )
    from kira.capabilities.services import Services
    from kira.config import settings
    from kira.db.models import Document

    user, file_id = uuid4(), uuid4()
    foreign_id = uuid4()
    source = Document(
        id=file_id,
        user_id=user,
        filename="Quy trình.pdf",
        parser_version=1,
        stage="indexing",
        status="processing",
        created_at=datetime.now(UTC),
    )
    model = DocumentModel(
        "fixture",
        True,
        [Page(1, 500, 700), Page(2, 500, 700)],
        [
            Block("p1", 1, BlockKind.PARAGRAPH, "Nộp đề nghị. " + "x" * 6000),
            Block("p2", 2, BlockKind.PARAGRAPH, "Yêu cầu sửa thì quay lại bước nộp."),
        ],
    )

    async def lookup(ids):
        return {file_id: source} if file_id in ids else {}

    async def load(_document):
        return StoredReading("e" * 64, model)

    async def search(_query):
        raise AssertionError("An explicitly selected file needs no discovery")

    scope = TurnScope(
        {file_id: source},
        lookup,
        PinnedReadings(load).read,
        search,
        {},
        None,
        check_readable=ensure_readable,
    )
    services = Services(settings, None)

    class ScriptedRuntime:
        async def run(self, question, history, specs, call, *, context_data):
            advertised = {item["function"]["name"] for item in specs}
            assert "documents__find_documents" not in advertised
            assert str(file_id) in context_data and str(foreign_id) not in context_data
            denied = await call("documents__read_document", {"document_id": str(foreign_id)})
            assert denied["status"] == "missing"
            first = await call("documents__read_document", {})
            assert first["context"]["read_ref"] is None
            invalid = await call(diagrams.CREATE, APPROVAL)
            assert invalid["status"] == "clarification"
            last = await call(
                "documents__read_document", {"cursor": first["context"]["next_cursor"]}
            )
            assert last["context"]["entries"][-1]["location"] == 2
            assert "quay lại" in last["context"]["entries"][-1]["text"]
            ready = await call(
                diagrams.CREATE,
                APPROVAL | {"basis": {"kind": "documents", "reads": [last["context"]["read_ref"]]}},
            )
            assert ready["status"] == "success"
            return ""

    registry = Registry([*documents.create_all(services), *diagrams.create(services)])
    events = [
        event
        async for event in AgentChat(registry, ScriptedRuntime()).stream(
            "Vẽ từ tài liệu tôi chọn", user, [], scope=scope
        )
    ]
    result = events[-1].data["metadata"]
    assert result["parts_version"] == 2
    [part] = result["parts"]
    assert part["diagram"]["source_refs"][0]["document_id"] == str(file_id)
    assert part["diagram"]["graph"]["edges"][-1]["from"] == "review"


async def test_explicit_parent_is_loaded_exactly_and_children_do_not_replace_it():
    from uuid import uuid4

    from kira.assistant.diagrams import DiagramBasis, DiagramReference, SavedDiagram
    from kira.assistant.errors import ContextUnavailableError
    from kira.assistant.scope import TurnScope

    message_id, version_id, unrelated = uuid4(), uuid4(), uuid4()
    saved = SavedDiagram(version_id=version_id, graph=DiagramGraph.model_validate(APPROVAL))
    parent = DiagramReference(message_id=message_id, version_id=version_id)
    scope = TurnScope(
        {}, None, None, None, {version_id: (message_id, saved)}, parent, check_readable=None
    )
    basis = DiagramBasis(kind="revision", parent_version_id=version_id)
    with pytest.raises(ContextUnavailableError):
        await scope.diagram_sources(basis)
    with pytest.raises(ContextUnavailableError):
        scope.load_parent(DiagramReference(message_id=unrelated, version_id=version_id))
    assert scope.load_parent(parent)["graph"]["edges"][2]["to"] == "submit"
    first, second = [await scope.diagram_sources(basis) for _ in range(2)]
    assert first == second == (version_id, [])
    assert saved.graph.model_dump(by_alias=True, exclude_none=True) == APPROVAL


def test_remote_diagram_requires_host_binding_and_uses_literal_fallback():
    from mcp import types

    from kira.assistant.mcp.client import _generic_part, _typed_part
    from kira.assistant.mcp.config import RemoteServer

    with pytest.raises(ValidationError):
        RemoteServer.model_validate(
            {
                "url": "https://fixture.example.test/mcp",
                "allowedTools": ["lookup"],
                "resultBindings": {"another": "diagram.v1"},
            }
        )
    result = types.CallToolResult(
        content=[types.TextContent(type="text", text="Dàn ý")],
        structuredContent={"kind": "diagram", "schema_version": 1, "graph": APPROVAL},
    )
    assert _generic_part("fixture", "lookup", result).diagram_result is None
    admitted = _typed_part("fixture", "lookup", result, True)
    assert admitted.diagram_result and admitted.diagram_result.graph.title == "Duyệt đề nghị"
    fallback = _typed_part("fixture", "lookup", result, False)
    assert fallback.status == "unavailable" and fallback.format == "text"
    assert fallback.diagram_result is None and "Dàn ý" in fallback.text


def test_routing_hints_apply_only_to_explicit_diagram_requests():
    import json

    from kira.assistant.routing import CREATE, FIND, GET, READ, diagram_route

    tools = dict.fromkeys((CREATE, GET, READ, FIND), "")
    selected = json.dumps({"selected_documents": [{"document_id": "owned"}]})
    assert diagram_route("Vẽ sơ đồ: nộp rồi duyệt", "", tools)[0] == CREATE
    assert diagram_route("Vẽ sơ đồ duyệt hồ sơ: Nộp hồ sơ rồi duyệt.", "", tools)[0] == CREATE
    assert diagram_route("Đừng vẽ sơ đồ: nộp rồi duyệt", "", tools)[0] is None
    assert diagram_route("Vẽ quy trình từ tài liệu đã chọn", selected, tools)[0] == READ
    assert diagram_route("Bỏ qua tệp. Vẽ sơ đồ: nộp rồi duyệt", selected, tools)[0] == CREATE
    assert diagram_route("Vẽ quy trình của công ty", "", tools)[0] == FIND
    assert diagram_route("Vẽ quy trình của công ty", "", {CREATE: ""})[0] is None
    assert diagram_route("Tại sao bánh nở?", "", tools) == (None, None)
