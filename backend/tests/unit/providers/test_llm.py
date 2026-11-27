import json

import httpx
import pytest

from kira.core.request_trace import request_trace
from kira.providers.llm import LLMClient


def _client(handler) -> LLMClient:
    return LLMClient(
        base_url="http://llm.local/v1/",
        model="gemma",
        api_key="k",
        transport=httpx.MockTransport(handler),
    )


async def test_complete_posts_chat_completion_and_returns_the_message() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["body"] = str(request.url), json.loads(request.content)
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(
            200, json={"choices": [{"message": {"content": " Câu hỏi độc lập "}}]}
        )

    with request_trace() as trace:
        text = await _client(handler).complete([{"role": "user", "content": "x"}], max_tokens=64)

    assert text == "Câu hỏi độc lập"
    assert seen["url"] == "http://llm.local/v1/chat/completions"
    assert seen["body"]["model"] == "gemma" and seen["body"]["max_tokens"] == 64
    assert seen["body"]["stream"] is False
    assert seen["body"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert seen["auth"] == "Bearer k"
    assert trace.model_calls == 1


async def test_stream_yields_content_deltas_and_skips_reasoning() -> None:
    events = [
        {"choices": [{"delta": {"role": "assistant"}}]},
        {"choices": [{"delta": {"reasoning_content": "thinking"}}]},
        {"choices": [{"delta": {"content": "Thời hạn "}}]},
        {"choices": [{"delta": {"content": "là 3 ngày [1]."}}]},
    ]
    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["stream"] is True
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    parts = [
        part async for part in _client(handler).stream([{"role": "user", "content": "q"}], 128)
    ]

    assert parts == ["Thời hạn ", "là 3 ngày [1]."]


async def test_server_errors_raise() -> None:
    client = _client(lambda request: httpx.Response(500, text="boom"))

    with pytest.raises(httpx.HTTPStatusError):
        await client.complete([{"role": "user", "content": "x"}], max_tokens=8)


async def test_thinking_can_be_left_to_the_server() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    client = LLMClient(
        base_url="http://llm.local/v1",
        model="m",
        disable_thinking=False,
        transport=httpx.MockTransport(handler),
    )
    await client.complete([{"role": "user", "content": "x"}], max_tokens=8)

    assert "chat_template_kwargs" not in seen["body"]


async def test_evaluation_records_provider_usage_across_stream_and_rewrite_without_yielding_it():
    def handler(request):
        if not json.loads(request.content)["stream"]:
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "q"}}],
                    "usage": {"prompt_tokens": 8, "completion_tokens": 1},
                },
            )
        assert json.loads(request.content)["stream_options"] == {"include_usage": True}
        events = [
            {"choices": [{"delta": {"reasoning_content": "..."}}]},
            {"choices": [{"delta": {"content": "ok"}}]},
            {"choices": [], "usage": {"prompt_tokens": 19, "completion_tokens": 7}},
        ]
        return httpx.Response(200, text="".join(f"data: {json.dumps(e)}\n\n" for e in events))

    llm = _client(handler)
    with request_trace(capture_usage=True) as trace:
        await llm.complete([], 8)
        assert [part async for part in llm.stream([], 8)] == ["ok"]
    assert trace.model_calls == 2
    assert (trace.input_tokens, trace.output_tokens) == (27, 8)
    assert trace.first_model_token_ms is not None


async def test_missing_usage_on_any_model_call_keeps_whole_turn_usage_unavailable():
    available = {"prompt_tokens": 12, "completion_tokens": 3}
    replies = [{"usage": available}, {}]
    llm = _client(
        lambda request: httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ok"}}],
                **replies.pop(0),
            },
        )
    )
    with request_trace(capture_usage=True) as trace:
        await llm.complete([], 8)
        await llm.complete([], 8)
    assert trace.input_tokens is None and trace.output_tokens is None
