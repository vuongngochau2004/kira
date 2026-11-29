"""Forward Harness inference to the deployment's single, fixed completion endpoint."""

from __future__ import annotations

import json
import secrets
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import httpx

if TYPE_CHECKING:
    from kira.config import Settings

MAX_STEPS = 12


@dataclass(frozen=True)
class RelaySettings:
    """Only the model connection data reaches the isolated relay process."""

    llm_model: str
    llm_base_url: str
    llm_api_key: str = field(repr=False)
    llm_timeout_seconds: float
    answer_max_tokens: int
    llm_disable_thinking: bool


@dataclass(frozen=True)
class TurnPolicy:
    """Match the tools advertised by this particular Harness invocation."""

    tools: frozenset[str]
    max_steps: int = MAX_STEPS
    first_tool: str | None = None
    history: tuple[dict, ...] = ()
    system_prompt: str = ""
    question: str | None = None
    after_tool: str = ""
    context_data: str = ""
    next_step: Callable[[list[dict]], tuple[str | None, str]] | None = None


@dataclass
class ModelTrace:
    started: float = field(default_factory=time.monotonic)
    calls: int = 0
    first_token_ms: int | None = None
    input_tokens: list[int] = field(default_factory=list)
    output_tokens: list[int] = field(default_factory=list)
    failure: str = ""

    _lock: Lock = field(default_factory=Lock, repr=False)

    def reserve_call(self, limit: int = MAX_STEPS) -> int | None:
        with self._lock:
            if self.calls >= limit:
                self.failure = "Harness model step budget exceeded"
                return None
            self.calls += 1
            return self.calls

    def observe(self, line: str) -> tuple[int, int] | None:
        if not line.startswith("data:") or line[5:].strip() == "[DONE]":
            return None
        try:
            chunk = json.loads(line[5:])
        except ValueError:
            return None
        if self.first_token_ms is None:
            for choice in chunk.get("choices", []):
                delta = choice.get("delta") or {}
                if (
                    delta.get("content")
                    or delta.get("tool_calls")
                    or delta.get("reasoning_content")
                ):
                    self.first_token_ms = round((time.monotonic() - self.started) * 1000)
                    break
        usage = chunk.get("usage") or {}
        if isinstance(usage.get("prompt_tokens"), int) and isinstance(
            usage.get("completion_tokens"), int
        ):
            return usage["prompt_tokens"], usage["completion_tokens"]
        return None


def check_endpoint(settings: Settings | RelaySettings) -> None:
    url = urlsplit(settings.llm_base_url)
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or not settings.llm_model.strip()
    ):
        raise ValueError(
            "Configure LLM_MODEL and an HTTP(S) LLM_BASE_URL without credentials or query"
        )


def _normalize_context_message(message: dict) -> dict:
    if message["role"] != "tool" or not isinstance(message.get("content"), str):
        return message
    try:
        data = json.loads(message["content"])
    except ValueError:
        return message
    if not isinstance(data, dict) or "context" not in data:
        return message
    return {**message, "content": json.dumps(data, ensure_ascii=False, separators=(",", ":"))}


def prepare_request(
    body: dict,
    settings: Settings | RelaySettings,
    trace: ModelTrace,
    policy: TurnPolicy,
) -> None:
    names = [tool["function"]["name"] for tool in body.get("tools", [])]
    if (
        len(names) != len(policy.tools)
        or set(names) != policy.tools
        or body["model"] != settings.llm_model
        or body["stream"] is not True
    ):
        raise ValueError("Harness did not advertise the authorized model and tools")
    step = trace.reserve_call(policy.max_steps)
    if step is None:
        raise ValueError(trace.failure)
    transcript = [m for m in body["messages"] if m["role"] in {"assistant", "tool"}]
    if policy.next_step is not None:
        transcript = [_normalize_context_message(m) for m in transcript]
    requested_tool = policy.first_tool if step == 1 else None
    guidance = policy.after_tool
    if step > 1 and policy.next_step is not None:
        candidate, instruction = policy.next_step(transcript)
        if candidate:
            requested_tool = f"mcp__kira__{candidate}"
        if instruction:
            guidance += "\n" + instruction
    if requested_tool in names and policy.next_step is not None:
        # The local Gemma template follows required choice more reliably with one offered tool.
        body["tools"] = [
            tool for tool in body["tools"] if tool["function"]["name"] == requested_tool
        ]
        body["tool_choice"] = "required"
    elif requested_tool in names:
        body["tool_choice"] = {"type": "function", "function": {"name": requested_tool}}
    elif names:
        body["tool_choice"] = "auto"
    if policy.question is not None:
        # sdk-minimal appends coding-session reminders (cwd, filesystem policy) as user
        # messages. Only KIRA supplies the system instruction and user history for chat.
        body["messages"] = [
            {"role": "system", "content": policy.system_prompt},
            *policy.history,
            *(
                [
                    {
                        "role": "user",
                        "content": "Dữ liệu tham chiếu của lượt (JSON): " + policy.context_data,
                    }
                ]
                if policy.context_data
                else []
            ),
            {"role": "user", "content": policy.question},
            *transcript,
        ]
        if body["messages"][-1]["role"] == "tool" and guidance:
            # Some local models emit only EOS when a compact tool receipt ends the
            # conversation. Explicitly request the next decision after that receipt.
            body["messages"].append({"role": "user", "content": guidance})
    body.pop("max_completion_tokens", None)
    body.update(
        temperature=0.2,
        max_tokens=settings.answer_max_tokens,
        stream_options={"include_usage": True},
    )
    if settings.llm_disable_thinking:
        body["chat_template_kwargs"] = {"enable_thinking": False}


@contextmanager
def model_transport(
    settings: Settings | RelaySettings, policy: TurnPolicy
) -> Iterator[tuple[str, str, ModelTrace]]:
    """Use an ephemeral authenticated loopback route. Only the host possesses the model key."""
    check_endpoint(settings)
    token = secrets.token_urlsafe(32)
    trace = ModelTrace()
    endpoint = settings.llm_base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {settings.llm_api_key}"} if settings.llm_api_key else {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass  # Request bodies, auth headers and document text stay out of diagnostics.

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/v1/chat/completions" or not secrets.compare_digest(
                self.headers.get("Authorization", ""), "Bearer " + token
            ):
                self.send_error(403)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4 * 1024 * 1024:
                    raise ValueError
                body = json.loads(self.rfile.read(size))
                prepare_request(body, settings, trace, policy)
            except (KeyError, TypeError, ValueError):
                if not trace.failure:
                    trace.failure = "Harness did not advertise the authorized model and tools"
                self.send_error(400)
                return
            try:
                with client.stream("POST", endpoint, headers=headers, json=body) as response:
                    if response.status_code != 200:
                        trace.failure = f"Configured model returned HTTP {response.status_code}"
                        self.send_error(502)
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    usage = None
                    for line in response.iter_lines():
                        usage = trace.observe(line) or usage
                        self.wfile.write((line + "\n").encode())
                        self.wfile.flush()
                    if usage is not None:
                        trace.input_tokens.append(usage[0])
                        trace.output_tokens.append(usage[1])
            except (httpx.HTTPError, OSError):
                trace.failure = "Configured model stream failed"

    with (
        httpx.Client(
            timeout=settings.llm_timeout_seconds, trust_env=False, follow_redirects=False
        ) as client,
        ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
    ):
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", token, trace
        finally:
            server.shutdown()
            thread.join()
