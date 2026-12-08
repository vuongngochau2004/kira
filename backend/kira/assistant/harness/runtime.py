"""Host a bounded Harness turn and dispatch its MCP calls on the API event loop."""

import asyncio
import json
import logging
import os
import re
import signal
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
from dataclasses import fields
from pathlib import Path
from typing import Literal

from kira.assistant.conversations.history import bound_history
from kira.config import Settings
from kira.providers.harness_transport import RelaySettings, check_endpoint

logger = logging.getLogger(__name__)

ToolCall = Callable[[str, dict], Awaitable[dict]]
BACKEND = Path(__file__).resolve().parents[3]
FRAME_LIMIT = 512 * 1024
# Inherited by tool dispatch tasks when the host starts its per-turn listener.
remote_call_deadline: ContextVar[float | None] = ContextVar("remote_call_deadline", default=None)


class HarnessError(RuntimeError):
    """Safe error class for a failed turn. Raw SDK errors can contain request data."""

    def __init__(self, stage: str):
        self.stage = stage
        super().__init__(f"Harness turn failed ({stage})")


class RemainingNotice(str):
    """A clarification or unavailable capability left over after host-rendered parts."""

    status: Literal["unavailable", "clarification", "outline", "success"] = "clarification"


_COMPLETE = re.compile(r'\s*\{\s*"kind"\s*:\s*"complete"\s*\}\s*$')


def _completion(answer: str, calls: int, *, read_only: bool = False) -> str:
    notice = _envelope(answer)
    if notice is not None:
        return notice
    # A small model may write prose and then the envelope: never show the JSON itself.
    text = answer.rstrip()
    decoder = json.JSONDecoder()
    for start in (i for i, char in enumerate(text) if char == "{"):
        try:
            _, end = decoder.raw_decode(text, start)
        except ValueError:
            continue
        if end == len(text) and (notice := _envelope(text[start:])) is not None:
            prose = text[:start].strip()
            return notice if calls or not prose else prose
    if not calls:
        return answer
    # Context-only reads show nothing to the user, so the model's prose is the answer.
    prose = _COMPLETE.sub("", answer).strip() if read_only else ""
    return "" if '"kind"' in prose else prose


def _envelope(answer: str) -> RemainingNotice | None:
    try:
        value = json.loads(answer)
    except ValueError:
        return None
    if (
        isinstance(value, dict)
        and set(value) == {"kind", "remaining"}
        and value["kind"] in ("clarification", "limitation", "outline", "answer")
    ):
        text = value.get("remaining")
        if isinstance(text, str) and text.strip():
            notice = RemainingNotice(text.strip())
            notice.status = {
                "limitation": "unavailable",
                "clarification": "clarification",
                "outline": "outline",
                "answer": "success",
            }[value["kind"]]
            return notice
    return None


class ToolHost:
    def __init__(self, tools: list[dict], call: ToolCall, max_calls: int):
        self.schemas = [spec["function"] for spec in tools]
        self.names = {schema["name"] for schema in self.schemas}
        if len(self.names) != len(self.schemas):
            raise ValueError("Duplicate tool names in this turn")
        self.call = call
        self.max_calls = max_calls
        self.calls = 0
        self.shown_result = False
        self.first_listed: float | None = None
        self.first_call: float | None = None
        self.last_receipt: float | None = None
        self.call_seconds = 0.0
        self.calls_by_tool: dict[str, tuple[int, float]] = {}
        self.tool_order: list[str] = []

    async def dispatch(self, request: dict) -> dict:
        if request.get("operation") == "list":
            if self.first_listed is None:
                self.first_listed = time.monotonic()
            return {"tools": self.schemas}
        name = request.get("name")
        args = request.get("arguments")
        if (
            request.get("operation") != "call"
            or not isinstance(name, str)
            or name not in self.names
            or not isinstance(args, dict)
        ):
            return {"outcome": "unavailable", "reason": "unauthorized_call"}
        if self.calls >= self.max_calls:
            return {"outcome": "unavailable", "reason": "tool_budget_exhausted"}
        self.calls += 1
        self.tool_order.append(name)
        started = time.monotonic()
        if self.first_call is None:
            self.first_call = started
        try:
            receipt = await self.call(name, args)
            self.shown_result |= "context" not in receipt
            return receipt
        finally:
            self.last_receipt = time.monotonic()
            duration = self.last_receipt - started
            self.call_seconds += duration
            count, total = self.calls_by_tool.get(name, (0, 0.0))
            self.calls_by_tool[name] = (count + 1, total + duration)

    def timings(self, started: float) -> dict:
        finished = time.monotonic()
        return {
            "tool_calls": self.calls,
            "tool_order": self.tool_order,
            "tool_timings": {
                name: {"attempts": count, "execution_ms": round(seconds * 1000)}
                for name, (count, seconds) in self.calls_by_tool.items()
            },
            "elapsed_ms": round((finished - started) * 1000),
            "tools_ready_ms": round((self.first_listed - started) * 1000)
            if self.first_listed is not None
            else None,
            "first_tool_call_ms": round((self.first_call - started) * 1000)
            if self.first_call is not None
            else None,
            "tool_execution_ms": round(self.call_seconds * 1000),
            "after_last_tool_ms": round((finished - self.last_receipt) * 1000)
            if self.last_receipt is not None
            else None,
        }

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            try:
                result = await self.dispatch(json.loads(await reader.readline()))
                data = json.dumps(result, ensure_ascii=False).encode()
                if len(data) > FRAME_LIMIT:
                    raise ValueError
            except Exception:
                data = b'{"outcome":"unavailable","reason":"tool_error"}'
            writer.write(data + b"\n")
            await writer.drain()
        except ConnectionError:
            pass  # The caller already closed this connection.
        finally:
            writer.close()
            with suppress(ConnectionError):
                await writer.wait_closed()

    @asynccontextmanager
    async def listen(self, path: str) -> AsyncIterator[None]:
        pending: dict[asyncio.Task, asyncio.StreamWriter] = {}
        closing = False

        def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            if closing:
                writer.close()
                return
            task = asyncio.create_task(self.handle(reader, writer))
            pending[task] = writer
            task.add_done_callback(pending.pop)

        server = await asyncio.start_unix_server(accept, path, limit=FRAME_LIMIT)
        try:
            yield
        finally:
            closing = True
            server.close()
            connections = tuple(pending.items())
            for task, writer in connections:
                # A callback cancelled before its first await has no chance to close
                # its writer. Close accepted sockets here as well as in the handler.
                writer.close()
                task.cancel()
            await asyncio.gather(*(task for task, _ in connections), return_exceptions=True)
            await server.wait_closed()


async def isolated_worker(job: dict) -> dict:
    # Limit the environment inherited by both the SDK and its MCP process.
    launch = asyncio.create_task(
        asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "kira.assistant.harness.worker",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            cwd=BACKEND,
            start_new_session=True,
            env={"PATH": os.defpath, "HOME": job["root"], "TMPDIR": job["root"], "PYTHONUTF8": "1"},
        )
    )
    try:
        process = await asyncio.shield(launch)
        stdout, _ = await process.communicate(json.dumps(job, ensure_ascii=False).encode())
    finally:
        # Cancellation can arrive during process creation. Always obtain and reap the child.
        process = await launch
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        await process.wait()
    try:
        reply = json.loads(stdout)
    except ValueError:
        raise HarnessError("runtime") from None
    if not isinstance(reply, dict) or (process.returncode and not reply.get("error")):
        raise HarnessError("runtime")
    return reply


class Runtime:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.last_trace: dict = {}

    async def run(
        self,
        question: str,
        history: list[dict],
        tools: list[dict],
        call: ToolCall,
        *,
        context_data: str = "",
    ) -> str:
        settings = self.settings
        check_endpoint(settings)
        host = ToolHost(tools, call, settings.agent_max_tool_calls)
        remote_names = {tool["function"]["name"] for tool in tools if tool.get("remote")}

        started = time.monotonic()
        trace: dict = {
            "model_calls": None,
            "first_token_ms": None,
            "input_tokens": None,
            "output_tokens": None,
        }
        timeout = settings.agent_turn_timeout_seconds
        deadline = asyncio.get_running_loop().time() + timeout
        budget = remote_call_deadline.set(deadline - min(5, timeout / 4))
        try:
            async with asyncio.timeout_at(deadline):
                # sockaddr_un paths must fit on Linux and macOS, even with a long system TMPDIR.
                with tempfile.TemporaryDirectory(prefix="kira-agent-", dir="/tmp") as root:
                    socket = str(Path(root) / "tools.sock")
                    job = {
                        "root": root,
                        "socket": socket,
                        "question": question,
                        "context_data": context_data,
                        "history": bound_history(history),
                        "tools": {
                            schema["name"]: ""
                            if schema["name"] in remote_names
                            else schema["description"]
                            for schema in host.schemas
                        },
                        "routes": list(dict.fromkeys(t["route"] for t in tools if "route" in t)),
                        "model": {f.name: getattr(settings, f.name) for f in fields(RelaySettings)},
                        "max_steps": settings.agent_max_steps,
                        "deadline": settings.agent_turn_timeout_seconds,
                    }
                    async with host.listen(socket):
                        reply = await isolated_worker(job)
            trace.update(reply.get("trace", {}))
            if reply.get("error") or not isinstance(reply.get("answer"), str):
                raise HarnessError(reply.get("error", "runtime"))
            return _completion(reply["answer"], host.calls, read_only=not host.shown_result)
        except TimeoutError:
            trace["failure_stage"] = "deadline"
            raise
        except asyncio.CancelledError:
            trace["failure_stage"] = "cancelled"
            raise
        except HarnessError as exc:
            trace["failure_stage"] = exc.stage
            raise
        finally:
            remote_call_deadline.reset(budget)
            trace.update(host.timings(started))
            self.last_trace = trace
            logger.info(
                "Harness turn model_calls=%s tool_calls=%s tokens_in=%s tokens_out=%s elapsed_ms=%s outcome=%s",
                trace["model_calls"],
                host.calls,
                trace["input_tokens"],
                trace["output_tokens"],
                trace["elapsed_ms"],
                trace.get("failure_stage", "completed"),
            )
