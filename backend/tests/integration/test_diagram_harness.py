"""Exercise the native ordered-read and diagram contracts through the pinned SDK."""

import json
from uuid import UUID

import pytest

from kira.assistant.harness.runtime import Runtime
from kira.assistant.registry import Registry
from kira.assistant.service import AgentChat
from kira.capabilities.diagrams import plugin as diagrams
from kira.capabilities.knowledge import plugin as documents
from kira.capabilities.services import Services
from kira.evaluation.assistant.diagram_fixtures import SOURCE_ID, fixture_scope

pytestmark = pytest.mark.integration
USER = UUID("6b23d66f-aaf2-4743-93d0-efdb68c6d014")


@pytest.fixture
def model_script():
    def script(payload):
        tool_results = [item["content"] for item in payload["messages"] if item["role"] == "tool"]
        if not tool_results:
            return "mcp__kira__documents__read_document", {"document_id": str(SOURCE_ID)}
        if len(tool_results) == 1:
            receipt = json.loads(tool_results[0])
            assert receipt["context"]["entries"][-1]["location"] == 2
            assert "tiếp tục nướng" in receipt["context"]["entries"][-1]["text"]
            return "mcp__kira__diagrams__create_diagram", {
                "title": "Làm bánh",
                "nodes": [
                    {"id": "bake", "kind": "step", "label": "Nướng đến khi chín"},
                    {"id": "check", "kind": "decision", "label": "Bánh đã chín?"},
                    {"id": "decorate", "kind": "step", "label": "Trang trí bánh"},
                ],
                "edges": [
                    {"from": "bake", "to": "check"},
                    {"from": "check", "to": "decorate", "label": "Đã chín"},
                    {"from": "check", "to": "bake", "label": "Chưa chín"},
                ],
                "basis": {"kind": "documents", "reads": [receipt["context"]["read_ref"]]},
            }
        return '{"kind":"complete"}'

    return script


async def test_selected_pdf_receipt_reaches_real_harness_and_native_diagram_tool(model):
    requests, config = model
    services = Services(config, None)
    registry = Registry([*documents.create_all(services), *diagrams.create(services)])
    scope = fixture_scope({"input": "selected"}, USER)
    runtime = Runtime(config)
    events = [
        event
        async for event in AgentChat(registry, runtime).stream(
            "Vẽ quy trình làm bánh từ tài liệu được chọn", USER, [], scope=scope
        )
    ]
    version = events[-1].data["metadata"]["parts"][0]["diagram"]
    assert version["graph"]["edges"][-1] == {"from": "check", "to": "bake", "label": "Chưa chín"}
    assert version["source_refs"][0]["document_id"] == str(SOURCE_ID)
    assert len(requests) == 3
    assert runtime.last_trace["tool_calls"] == 2
