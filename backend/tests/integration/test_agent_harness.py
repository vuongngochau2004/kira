"""Run the installed SDK, runtime binary and stdio MCP against a deterministic local model."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import fields
from pathlib import Path

import pytest

from kira.assistant.harness.runtime import BACKEND, Runtime, ToolHost
from kira.providers.harness_transport import RelaySettings

pytestmark = pytest.mark.integration


def spec(name: str) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": "Deterministic test lookup: " + name,
            "parameters": {
                "type": "object",
                "properties": {"key": {"type": "string", "enum": ["Oslo"]}},
                "required": ["key"],
                "additionalProperties": False,
            },
        },
    }


@pytest.mark.parametrize("names", [[], ["weather"], ["documents"], ["documents", "weather"]])
async def test_real_sdk_exposes_exact_tools_and_continues_after_mcp_results(model, names):
    requests, config = model
    calls = []
    runtime = Runtime(config)
    schemas = [spec("documents"), spec("weather")]

    async def call(name, args):
        calls.append((name, args))
        if name == "documents":
            raise RuntimeError("private test exception")
        return {"status": "success", "part": len(calls)}

    history = [
        {"role": "user", "content": "old question"},
        {"role": "assistant", "content": "old answer"},
    ]
    text = await runtime.run("yêu cầu " + " ".join(names), history, schemas, call)
    assert text == ("" if names else "Câu trả lời trực tiếp."), [
        p["messages"][1:] for p in requests
    ]
    assert calls == [(name, {"key": "Oslo"}) for name in names]
    assert len(requests) == runtime.last_trace["model_calls"] == len(names) + 1
    assert runtime.last_trace["input_tokens"] == 12 * len(requests)
    assert runtime.last_trace["tool_calls"] == len(calls)
    if calls:
        assert 0 <= runtime.last_trace["tools_ready_ms"] <= runtime.last_trace["first_tool_call_ms"]
        assert 0 <= runtime.last_trace["after_last_tool_ms"] <= runtime.last_trace["elapsed_ms"]
    else:
        assert runtime.last_trace["first_tool_call_ms"] is None
        assert runtime.last_trace["after_last_tool_ms"] is None
    for payload in requests:
        assert payload["tool_choice"] == "auto"
        assert {t["function"]["name"] for t in payload["tools"]} == {
            "mcp__kira__" + s["function"]["name"] for s in schemas
        }
        assert all(
            t["function"]["parameters"]["properties"]["key"]["enum"] == ["Oslo"]
            for t in payload["tools"]
        )
        assert payload["messages"][1:3] == history
        assert "private test exception" not in str(payload)
    if "documents" in names:
        assert any(
            "tool_error" in str(m["content"])
            for m in requests[-1]["messages"]
            if m["role"] == "tool"
        )


async def test_concurrent_sessions_have_independent_permissions_and_history(model):
    requests, config = model

    async def call(name, args):
        return {"status": "success"}

    await asyncio.gather(
        Runtime(config).run(
            "A documents", [{"role": "user", "content": "only A"}], [spec("documents")], call
        ),
        Runtime(config).run("/help B", [{"role": "user", "content": "only B"}], [], call),
    )
    assert len(requests) == 3
    for payload in requests:
        history = payload["messages"][1]["content"]
        names = [t["function"]["name"] for t in payload.get("tools", [])]
        assert names == (["mcp__kira__documents"] if history == "only A" else [])
        assert ("only A" in str(payload)) != ("only B" in str(payload))


async def test_disconnect_kills_sdk_process_group_and_cancels_running_handler(model, monkeypatch):
    _, config = model
    started, stopped = asyncio.Event(), asyncio.Event()
    processes = []
    launch = asyncio.create_subprocess_exec

    async def track(*args, **kwargs):
        proc = await launch(*args, **kwargs)
        processes.append(proc)
        return proc

    async def call(*_):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", track)
    task = asyncio.create_task(Runtime(config).run("weather", [], [spec("weather")], call))
    try:
        await asyncio.wait_for(started.wait(), timeout=45)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert stopped.is_set()
    assert len(processes) == 1
    async with asyncio.timeout(3):
        while True:
            try:
                os.killpg(processes[0].pid, 0)
            except ProcessLookupError:
                break
            await asyncio.sleep(0.02)


async def test_cold_and_warm_sdk_sessions_against_same_stub(model):
    requests, config = model

    async def unexpected(*_):
        pytest.fail("A direct answer does not require tools")

    with tempfile.TemporaryDirectory(dir="/tmp") as root:
        socket = str(Path(root) / "tools.sock")
        host = ToolHost([spec("weather")], unexpected, 1)
        async with host.listen(socket):
            job = {
                "root": root,
                "socket": socket,
                "deadline": 45,
                "model": {f.name: getattr(config, f.name) for f in fields(RelaySettings)},
            }
            sample = await asyncio.to_thread(
                subprocess.run,
                [sys.executable, "-m", "tests.integration.agent_startup_sample"],
                cwd=BACKEND,
                env={"HOME": root, "TMPDIR": root, "PATH": os.defpath, "PYTHONUTF8": "1"},
                input=json.dumps(job),
                capture_output=True,
                text=True,
                timeout=90,
                check=True,
            )
    timings = json.loads(sample.stdout)
    assert len(requests) == 3
    for i, payload in enumerate(requests):
        # Each fresh SDK session receives exactly its own input.
        assert [j for j in range(3) if f"Startup measurement {j}" in str(payload)] == [i]
    print("SDK session latency (localhost fixture):", timings)
