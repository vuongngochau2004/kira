import json

from kira.capabilities.diagrams.routing import CREATE, FIND, GET, READ, diagram_route


def test_routing_hints_apply_only_to_explicit_diagram_requests():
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


def test_worker_resolves_the_route_the_plugin_declares():
    from kira.assistant.harness import worker
    from kira.capabilities.diagrams import plugin
    from kira.capabilities.services import Services
    from kira.config import settings

    specs = [entry.spec() for entry in plugin.create(Services(settings, None))]
    job = {
        "routes": [spec["route"] for spec in specs if "route" in spec],
        "tools": {spec["function"]["name"]: "" for spec in specs},
    }
    assert job["routes"] == ["kira.capabilities.diagrams.routing:diagram_route"]
    assert worker.route(job | {"question": "Vẽ sơ đồ: nộp rồi duyệt"})[0] == CREATE
    assert worker.route(job | {"question": "Thời tiết Hà Nội?"}) == (None, None)
