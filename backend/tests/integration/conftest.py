"""Local deterministic model for integration tests running the installed Harness."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from kira.assistant.harness.worker import AFTER_TOOL
from kira.config import settings


@pytest.fixture
def model_script():
    return None


@pytest.fixture
def model(model_script):
    requests = []

    class Model(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):  # noqa: N802
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(payload)
            messages = payload["messages"]
            question = next(
                m["content"]
                for m in reversed(messages)
                if m["role"] == "user" and m["content"] != AFTER_TOOL
            )
            done = sum(m["role"] == "tool" for m in messages)
            targets = [
                tool["function"]["name"]
                for tool in payload.get("tools", [])
                if tool["function"]["name"].removeprefix("mcp__kira__").split("__")[0]
                in str(question)
            ]
            if model_script is not None:
                reply = model_script(payload)
            elif done < len(targets):
                reply = (targets[done], {"key": "Oslo"})
            else:
                reply = "Câu trả lời trực tiếp."
            if isinstance(reply, tuple):
                name, arguments = reply
                delta = {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": f"call{done}",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(arguments, ensure_ascii=False),
                            },
                        }
                    ],
                }
                finish = "tool_calls"
            else:
                delta = {"role": "assistant", "content": reply}
                finish = "stop"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for data, reason in [(delta, None), ({}, finish)]:
                event = {
                    "id": "test",
                    "object": "chat.completion.chunk",
                    "model": "test",
                    "choices": [{"index": 0, "delta": data, "finish_reason": reason}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 3},
                }
                self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")

    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as endpoint:
        thread = Thread(target=endpoint.serve_forever, daemon=True)
        thread.start()
        try:
            yield (
                requests,
                settings.model_copy(
                    update={
                        "llm_base_url": f"http://127.0.0.1:{endpoint.server_port}/v1",
                        "llm_model": "test",
                        "llm_api_key": "",
                    }
                ),
            )
        finally:
            endpoint.shutdown()
            thread.join()
