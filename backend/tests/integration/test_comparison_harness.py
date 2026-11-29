"""Exercise the real SDK, packaged binary, MCP plugin, and model protocol."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from kira.capabilities.knowledge.comparison import harness
from kira.config import settings
from kira.providers.harness_transport import model_transport

pytestmark = pytest.mark.integration


def test_sdk_continues_from_scoped_stdio_result(tmp_path, monkeypatch):
    package = tmp_path / "kira" / "capabilities" / "knowledge" / "comparison"
    package.mkdir(parents=True)
    for parent in (package, package.parent, package.parent.parent, tmp_path / "kira"):
        (parent / "__init__.py").touch()
    (package / "mcp_server.py").write_text("""
from mcp.server.fastmcp import FastMCP
server = FastMCP("kira")
@server.tool()
def search_documents(side: str, query: str) -> str:
    return "Verified test passage."
@server.tool()
def read_document_page(side: str, page: int) -> str:
    return "page text"
server.run()
""")
    monkeypatch.setattr(harness, "BACKEND", tmp_path)
    monkeypatch.setenv("KIRA_COMPARE_MCP_ENV", "{}")
    requests = []

    class Model(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):  # noqa: N802
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(payload)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if len(requests) == 1:
                call = {
                    "name": "mcp__kira__search_documents",
                    "arguments": json.dumps({"side": "A", "query": "approval"}),
                }
                delta = {
                    "role": "assistant",
                    "tool_calls": [
                        {"index": 0, "id": "test-call", "type": "function", "function": call}
                    ],
                }
                finish = "tool_calls"
            else:
                delta = {"role": "assistant", "content": "comparison done"}
                finish = "stop"
            for block, stop in [(delta, None), ({}, finish)]:
                event = {
                    "id": "test",
                    "object": "chat.completion.chunk",
                    "model": "test-model",
                    "choices": [{"index": 0, "delta": block, "finish_reason": stop}],
                }
                self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as endpoint:
        thread = Thread(target=endpoint.serve_forever, daemon=True)
        thread.start()
        try:
            cfg = settings.model_copy(
                update={
                    "llm_model": "test-model",
                    "llm_api_key": "",
                    "llm_base_url": f"http://127.0.0.1:{endpoint.server_port}/v1",
                    "llm_disable_thinking": True,
                }
            )
            with model_transport(cfg, harness.COMPARISON_POLICY) as (url, token, trace):
                monkeypatch.setenv("KIRA_COMPARE_RELAY_KEY", token)
                result = harness.run_worker(
                    {
                        "root": str(tmp_path),
                        "model": cfg.llm_model,
                        "base_url": url,
                        "max_tokens": 512,
                        "question": "Who approves?",
                    }
                )
        finally:
            endpoint.shutdown()
            thread.join()
    assert result["raw"] == "comparison done"
    assert result["tools"] == [{"tool": "mcp__kira__search_documents", "side": "A", "page": None}]
    assert trace.calls == len(requests) == 2
    assert requests[0]["tool_choice"] == {
        "type": "function",
        "function": {"name": "mcp__kira__search_documents"},
    }
    for payload in requests:
        assert {t["function"]["name"] for t in payload["tools"]} == harness.COMPARISON_POLICY.tools
        assert payload["temperature"] == 0.2
        assert payload["chat_template_kwargs"] == {"enable_thinking": False}
        assert payload["max_tokens"] == cfg.answer_max_tokens
    assert any(
        m["role"] == "tool" and "Verified test passage." in m["content"]
        for m in requests[1]["messages"]
    )
