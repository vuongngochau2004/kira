import asyncio
import json
from pathlib import Path

import pytest

from kira.assistant.harness import runtime
from kira.assistant.harness.runtime import RemainingNotice, Runtime, ToolHost
from kira.config import settings


def spec(name: str) -> dict:
    return {
        "type": "function",
        "function": {"name": name, "description": name, "parameters": {"type": "object"}},
    }


async def test_host_only_dispatches_authorized_calls_and_reserves_budget_before_awaiting():
    calls = []

    async def call(name, args):
        calls.append(name)
        await asyncio.sleep(0)
        return {"status": "success"}

    host = ToolHost([spec("weather")], call, 2)

    def request(name):
        return {"operation": "call", "name": name, "arguments": {}}

    assert (await host.dispatch(request("other")))["reason"] == "unauthorized_call"
    responses = await asyncio.gather(*(host.dispatch(request("weather")) for _ in range(8)))
    assert len(calls) == host.calls == 2
    assert sum(r.get("reason") == "tool_budget_exhausted" for r in responses) == 6


def test_only_an_explicit_remaining_notice_can_follow_a_completed_part():
    notice = runtime._completion('{"kind":"limitation","remaining":"Thiếu nguồn thời tiết."}', 1)
    assert isinstance(notice, RemainingNotice)
    assert notice.status == "unavailable"
    assert notice == "Thiếu nguồn thời tiết."
    assert runtime._completion("Arbitrary restatement", 1) == ""
    assert runtime._completion('{"kind":"complete"}', 1) == ""
    assert runtime._completion("Direct reply", 0) == "Direct reply"


@pytest.mark.parametrize("disconnect", [True, False])
async def test_disconnect_and_deadline_cancel_host_call_and_remove_private_socket(
    monkeypatch, disconnect
):
    entered = asyncio.Event()
    cleaned = asyncio.Event()
    paths = []

    async def fake_worker(job):
        paths.append(Path(job["root"]))
        _, writer = await asyncio.open_unix_connection(job["socket"])
        try:
            writer.write(
                json.dumps({"operation": "call", "name": "weather", "arguments": {}}).encode()
                + b"\n"
            )
            await writer.drain()
            await asyncio.Event().wait()
        finally:
            writer.close()
            await writer.wait_closed()

    async def call(name, args):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    monkeypatch.setattr(runtime, "isolated_worker", fake_worker)
    cfg = settings.model_copy(update={"llm_model": "demo", "agent_turn_timeout_seconds": 1})
    runner = Runtime(cfg)
    task = asyncio.create_task(runner.run("?", [], [spec("weather")], call))
    await asyncio.wait_for(entered.wait(), timeout=1)
    if disconnect:
        task.cancel()
    with pytest.raises(asyncio.CancelledError if disconnect else TimeoutError):
        await task
    assert cleaned.is_set()
    assert not paths[0].exists()
    assert runner.last_trace["failure_stage"] == ("cancelled" if disconnect else "deadline")


def test_standalone_clarification_displays_only_the_question_but_keeps_requested_json():
    answer = runtime._completion(
        '{"kind":"clarification","remaining":"Bạn muốn tra thành phố nào?"}', 0
    )
    assert isinstance(answer, RemainingNotice) and answer.status == "clarification"
    assert answer == "Bạn muốn tra thành phố nào?"
    example = '{"kind":"forecast","remaining":"example field"}'
    assert runtime._completion(example, 0) == example


def test_a_trailing_envelope_after_prose_is_never_shown_raw():
    prose = "Bạn muốn tôi vẽ quy trình của tài liệu này phải không?"
    envelope = '{"kind":"clarification","remaining":"Bạn muốn tôi đọc tài liệu {tên} không?"}'
    assert runtime._completion(f"{prose}\n\n{envelope}", 0) == prose
    notice = runtime._completion(f"{prose}\n\n{envelope}", 1)
    assert isinstance(notice, RemainingNotice) and notice.status == "clarification"
    assert notice == "Bạn muốn tôi đọc tài liệu {tên} không?"


def test_prose_after_context_only_reads_is_the_answer():
    assert runtime._completion("Ba ngày làm việc.", 1, read_only=True) == "Ba ngày làm việc."
    assert runtime._completion('{"kind":"complete"}', 1, read_only=True) == ""
    assert runtime._completion('{"kind":"other"}', 1, read_only=True) == ""
    reply = 'Ba ngày.\n\n{"kind":"complete"}'
    assert runtime._completion(reply, 1, read_only=True) == "Ba ngày."
    assert runtime._completion(reply, 1, read_only=False) == ""
    assert runtime._completion("Arbitrary restatement", 1, read_only=False) == ""
