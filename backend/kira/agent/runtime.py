"""Host a bounded Harness turn and dispatch its MCP calls on the API event loop."""

import asyncio
import json
import logging
import os
import signal
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import fields
from pathlib import Path
from typing import Literal

from kira.chat.history import bound_history
from kira.config import Settings
from kira.providers.harness_transport import RelaySettings, check_endpoint

logger = logging.getLogger(__name__)

ToolCall = Callable[[str, dict], Awaitable[dict]]
BACKEND = Path(__file__).resolve().parents[2]
FRAME_LIMIT = 512 * 1024


class HarnessError(RuntimeError):
    """Safe error class for a failed turn. Raw SDK errors can contain request data."""

    def __init__(self, stage: str):
        self.stage = stage
        super().__init__(f"Harness turn failed ({stage})")


class RemainingNotice(str):
    """A clarification or unavailable capability left over after host-rendered parts."""

    status: Literal["unavailable", "clarification"] = "clarification"


def _completion(answer: str, calls: int) -> str:
    fallback = "" if calls else answer
    try:
        value = json.loads(answer)
    except ValueError:
        return fallback
    if (
        isinstance(value, dict)
        and set(value) == {"kind", "remaining"}
        and value["kind"] in ("clarification", "limitation")
    ):
        text = value.get("remaining")
        if isinstance(text, str) and text.strip():
            notice = RemainingNotice(text.strip())
            notice.status = "unavailable" if value["kind"] == "limitation" else "clarification"
            return notice
    return fallback


class ToolHost:
    def __init__(self, tools: list[dict], call: ToolCall, max_calls: int):
        self.schemas = [spec["function"] for spec in tools]
        self.names = {schema["name"] for schema in self.schemas}
        if len(self.names) != len(self.schemas):
            raise ValueError("Duplicate tool names in this turn")
        self.call = call
        self.max_calls = max_calls
        self.calls = 0
        self.first_listed: float | None = None
        self.first_call: float | None = None
        self.last_receipt: float | None = None
        self.call_seconds = 0.0

    async def dispatch(self, request: dict) -> dict:
        if request.get("operation") == "list":
            if self.first_listed is None:
                self.first_listed = time.monotonic()
            return {"tools": self.schemas}
        name = request.get("name")
        args = request.get("arguments")
        if (
            request.get("operation") != "call"
            or name not in self.names
            or not isinstance(args, dict)
        ):
            return {"outcome": "unavailable", "reason": "unauthorized_call"}
        if self.calls >= self.max_calls:
            return {"outcome": "unavailable", "reason": "tool_budget_exhausted"}
        self.calls += 1
        started = time.monotonic()
        if self.first_call is None:
            self.first_call = started
        try:
            return await self.call(name, args)
        finally:
            self.last_receipt = time.monotonic()
            self.call_seconds += self.last_receipt - started

    def timings(self, started: float) -> dict[str, int | None]:
        finished = time.monotonic()
        return {
            "tool_calls": self.calls,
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
            "kira.agent.worker",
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
        self, question: str, history: list[dict], tools: list[dict], call: ToolCall
    ) -> str:
        settings = self.settings
        check_endpoint(settings)
        host = ToolHost(tools, call, settings.agent_max_tool_calls)
        started = time.monotonic()
        trace: dict = {
            "model_calls": None,
            "first_token_ms": None,
            "input_tokens": None,
            "output_tokens": None,
        }
        try:
            async with asyncio.timeout(settings.agent_turn_timeout_seconds):
                # sockaddr_un paths must fit on Linux and macOS, even with a long system TMPDIR.
                with tempfile.TemporaryDirectory(prefix="kira-agent-", dir="/tmp") as root:
                    socket = str(Path(root) / "tools.sock")
                    job = {
                        "root": root,
                        "socket": socket,
                        "question": question,
                        "history": bound_history(history),
                        "tools": {schema["name"]: schema["description"] for schema in host.schemas},
                        "model": {f.name: getattr(settings, f.name) for f in fields(RelaySettings)},
                        "max_steps": settings.agent_max_steps,
                        "deadline": settings.agent_turn_timeout_seconds,
                    }
                    async with host.listen(socket):
                        reply = await isolated_worker(job)
            trace.update(reply.get("trace", {}))
            if reply.get("error") or not isinstance(reply.get("answer"), str):
                raise HarnessError(reply.get("error", "runtime"))
            return _completion(reply["answer"], host.calls)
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
