"""Client for the self-hosted OpenAI-compatible chat completion server (vLLM, llama.cpp, ...)."""

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from kira.config import settings
from kira.core.request_trace import capturing_usage, record_model_call, record_model_delta

Messages = list[dict[str, str]]


class LLMClient:
    """``POST {base_url}/chat/completions``; ``base_url`` already ends with ``/v1``."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout: float | None = None,
        disable_thinking: bool | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._url = f"{(base_url or settings.llm_base_url).rstrip('/')}/chat/completions"
        self._model = model or settings.llm_model
        self._api_key = settings.llm_api_key if api_key is None else api_key
        self._timeout = timeout or settings.llm_timeout_seconds
        self._disable_thinking = (
            settings.llm_disable_thinking if disable_thinking is None else disable_thinking
        )
        self._transport = transport

    def _http(self) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        return httpx.AsyncClient(timeout=self._timeout, headers=headers, transport=self._transport)

    def _payload(self, messages: Messages, max_tokens: int, temperature: float, stream: bool):
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": stream,
        }
        if self._disable_thinking:
            # Thinking models otherwise spend the token budget on reasoning before any answer text.
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        return payload

    async def complete(self, messages: Messages, max_tokens: int, temperature: float = 0.0) -> str:
        """The whole reply as one string."""
        started, outcome = time.perf_counter(), "error"
        usage = None
        try:
            async with self._http() as client:
                response = await client.post(
                    self._url, json=self._payload(messages, max_tokens, temperature, stream=False)
                )
            response.raise_for_status()
            body = response.json()
            usage = _usage(body)
            message = body["choices"][0].get("message") or {}
            outcome = "ok"
            return str(message.get("content") or "").strip()
        finally:
            record_model_call((time.perf_counter() - started) * 1000, outcome, usage)

    async def stream(
        self, messages: Messages, max_tokens: int, temperature: float = 0.2
    ) -> AsyncIterator[str]:
        """Content deltas as they arrive; reasoning deltas of thinking models are skipped."""
        started, outcome = time.perf_counter(), "error"
        payload = self._payload(messages, max_tokens, temperature, stream=True)
        if capturing_usage():
            payload["stream_options"] = {"include_usage": True}
        usage = None
        try:
            async with (
                self._http() as client,
                client.stream("POST", self._url, json=payload) as resp,
            ):
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        event = json.loads(data)
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    usage = _usage(event) or usage
                    choices = event.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    text = delta.get("content")
                    if text or delta.get("reasoning_content") or delta.get("tool_calls"):
                        record_model_delta()
                    if text:
                        yield str(text)
            outcome = "ok"
        finally:
            record_model_call((time.perf_counter() - started) * 1000, outcome, usage)


def _usage(body: dict) -> tuple[int, int] | None:
    usage = body.get("usage")
    if not isinstance(usage, dict):
        return None
    prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
    if type(prompt) is int and prompt >= 0 and type(completion) is int and completion >= 0:
        return prompt, completion
    return None
