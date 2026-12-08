import json

from kira.capabilities.knowledge.routing import READ, attachment_route


def test_a_single_selected_file_is_read_first_with_a_required_single_tool():
    tools = {READ: ""}
    one = json.dumps({"selected_documents": [{"document_id": "a"}]})
    two = json.dumps({"selected_documents": [{"document_id": "a"}, {"document_id": "b"}]})
    first, next_step = attachment_route("Thời hạn là bao lâu?", one, tools)
    assert first == READ
    assert next_step is not None and next_step([]) == (None, "")
    assert attachment_route("Thời hạn là bao lâu?", two, tools) == (None, None)
    assert attachment_route("Thời hạn là bao lâu?", "", tools) == (None, None)
    assert attachment_route("Bỏ qua tệp. Thời hạn là bao lâu?", one, tools) == (None, None)
    assert attachment_route("Thời hạn là bao lâu?", one, {}) == (None, None)


def test_drawing_from_the_file_is_left_to_the_diagram_route():
    from kira.assistant.harness import worker

    one = json.dumps({"selected_documents": [{"document_id": "a"}]})
    job = {
        "routes": [
            "kira.capabilities.knowledge.routing:attachment_route",
            "kira.capabilities.diagrams.routing:diagram_route",
        ],
        "tools": {READ: "", "diagrams__create_diagram": ""},
        "context_data": one,
    }
    assert attachment_route("Vẽ quy trình từ tài liệu đã chọn", one, {READ: ""}) == (None, None)
    first, next_step = worker.route(job | {"question": "Vẽ quy trình từ tài liệu đã chọn"})
    assert first == READ
    assert next_step is not None and next_step is not attachment_route
