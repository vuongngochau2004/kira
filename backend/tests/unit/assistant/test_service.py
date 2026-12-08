import asyncio
from uuid import uuid4

import pytest
from pydantic import BaseModel

from kira.assistant.registry import Plugin, Registry
from kira.assistant.schemas import Part
from kira.assistant.service import AgentChat


class Lookup(BaseModel):
    query: str


def plug(name, handler, **kwargs):
    return Plugin(name=name, description=f"Use {name}", arguments=Lookup, handler=handler, **kwargs)


async def test_independent_results_keep_order_citations_and_failure():
    owner = uuid4()

    async def documents(args, context):
        assert context.user_id == owner
        await asyncio.sleep(0.01)
        return Part(
            plugin="documents", text="Quy chế [3]", citations=[{"number": 3, "page_start": 2}]
        )

    async def broken(*_):
        raise RuntimeError("private provider detail")

    class Runtime:
        async def run(self, question, history, tools, call):
            assert len(tools) == 2
            await asyncio.gather(
                call("documents", {"query": "chi phí"}), call("weather", {"query": "Oslo"})
            )
            return "Incorrect paraphrase"

    service = AgentChat(
        Registry([plug("documents", documents), plug("weather", broken)]), Runtime()
    )
    events = [e async for e in service.stream("mixed", owner, [])]
    final = events[-1].data
    assert final["answer"].startswith("Quy chế [1]")
    assert final["citations"] == [{"number": 1, "page_start": 2}]
    assert [p["status"] for p in final["metadata"]["parts"]] == ["success", "unavailable"]
    assert "private" not in final["answer"]
    assert "paraphrase" not in final["answer"]
    assert [e.kind for e in events].count("token") == 1


async def test_authorization_at_advertisement_and_invocation():
    async def run(*_):
        pytest.fail("unauthorized call")

    registry = Registry([plug("internal", run, roles=("admin",))])

    class Runtime:
        async def run(self, question, history, tools, call):
            assert not tools
            with pytest.raises(ValueError):
                await call("internal", {"query": "?"})
            return "A direct answer"

    events = [e async for e in AgentChat(registry, Runtime()).stream("q", uuid4(), [])]
    assert events[-1].data["answer"] == "A direct answer"


async def test_duplicate_parallel_reads_execute_and_render_once():
    calls = []

    async def read(args, ctx):
        calls.append(args.query)
        await asyncio.sleep(0)
        return Part(plugin="docs", text="one result")

    class Runtime:
        async def run(self, question, history, tools, call):
            results = await asyncio.gather(*(call("docs", {"query": "abc"}) for _ in range(2)))
            assert results[0] == results[1]
            return ""

    service = AgentChat(Registry([plug("docs", read)]), Runtime())
    events = [e async for e in service.stream("q", uuid4(), [])]
    assert calls == ["abc"]
    assert events[-1].data["answer"] == "one result"


async def test_mixed_with_disabled_capability_keeps_host_answer_and_model_limitation():
    from kira.assistant.harness.runtime import RemainingNotice

    async def read(*_):
        return Part(plugin="documents", text="Khoản chi [1]", citations=[{"number": 1}])

    class Runtime:
        async def run(self, question, history, tools, call):
            await call("documents", {"query": "chi phí"})
            return RemainingNotice("Chưa bật tra cứu thời tiết.")

    service = AgentChat(Registry([plug("documents", read)]), Runtime())
    events = [e async for e in service.stream("q", uuid4(), [])]
    assert events[-1].data["answer"] == "Khoản chi [1]\n\nChưa bật tra cứu thời tiết."


async def test_clarification_after_invalid_arguments_is_a_usable_turn():
    from kira.assistant.harness.runtime import RemainingNotice

    async def never_called(*_):
        pytest.fail("Rejected arguments must not reach the plugin")

    class Runtime:
        async def run(self, question, history, tools, call):
            response = await call("lookup", {"unexpected": "value"})
            assert response["status"] == "invalid_arguments"
            return RemainingNotice("Bạn muốn tra nội dung nào?")

    service = AgentChat(Registry([plug("lookup", never_called)]), Runtime())
    events = [e async for e in service.stream("q", uuid4(), [])]
    assert events[-1].data["metadata"]["parts"][0]["status"] == "clarification"


async def test_two_paraphrased_calls_returning_the_same_evidence_display_it_once():
    async def read(*_):
        return Part(
            plugin="documents", text="Quy chế [1].", citations=[{"number": 1, "page_start": 4}]
        )

    class Runtime:
        async def run(self, question, history, tools, call):
            await call("documents", {"query": "q1"})
            await call("documents", {"query": "q2"})
            return ""

    agent = AgentChat(Registry([plug("documents", read)]), Runtime())
    events = [e async for e in agent.stream("q", uuid4(), [])]
    assert events[-1].data["answer"] == "Quy chế [1]."
    assert len(events[-1].data["citations"]) == 1


async def test_outage_does_not_turn_into_a_claim_of_absent_evidence():
    from kira.assistant.harness.runtime import RemainingNotice

    async def outage(*_):
        raise TimeoutError

    class Runtime:
        async def run(self, question, history, tools, call):
            await call("documents", {"query": "Quy chế"})
            return RemainingNotice("Không có quy định này.")

    agent = AgentChat(Registry([plug("documents", outage)]), Runtime())
    final = [e async for e in agent.stream("q", uuid4(), [])][-1].data
    assert [p["status"] for p in final["metadata"]["parts"]] == ["unavailable"]
    assert "Không có quy định" not in final["answer"]


async def test_slow_remote_call_leaves_time_to_complete_a_mixed_turn():
    from dataclasses import replace

    from kira.assistant.harness.runtime import remote_call_deadline

    async def slow(args, ctx):
        await asyncio.Event().wait()

    async def healthy(args, ctx):
        return Part(plugin="documents", text="Office policy")

    class MixedRuntime:
        async def run(self, question, history, tools, call):
            token = remote_call_deadline.set(asyncio.get_running_loop().time() + 0.03)
            try:
                assert (await call("remote", {"query": "?"}))["status"] == "unavailable"
                assert (await call("documents", {"query": "?"}))["status"] == "success"
                return ""
            finally:
                remote_call_deadline.reset(token)

    agent = AgentChat(
        Registry([plug("documents", healthy)]),
        MixedRuntime(),
        connections=lambda role: [
            replace(plug("remote", slow), remote_schema=Lookup.model_json_schema())
        ],
    )
    async with asyncio.timeout(2):
        events = [event async for event in agent.stream("?", uuid4(), [])]
    assert [p["status"] for p in events[-1].data["metadata"]["parts"]] == ["unavailable", "success"]


async def test_large_remote_catalog_keeps_local_tools_and_dispatch_matches_advertisement(
    monkeypatch,
):
    from dataclasses import replace

    from kira.assistant import service

    async def local(args, ctx):
        return Part(plugin="documents", text="Office policy")

    class SelectLocal:
        async def run(self, question, history, tools, call):
            assert [t["function"]["name"] for t in tools] == ["documents", "small"]
            with pytest.raises(ValueError, match="unavailable"):
                await call("large", {"query": "?"})
            await call("documents", {"query": "?"})
            return ""

    monkeypatch.setattr(service, "FRAME_LIMIT", 2048)
    oversized = replace(
        plug("large", local), description="x" * 2048, remote_schema=Lookup.model_json_schema()
    )
    agent = AgentChat(
        Registry([plug("documents", local)]),
        SelectLocal(),
        connections=lambda role: [oversized, plug("small", local)],
    )
    events = [event async for event in agent.stream("?", uuid4(), [])]
    assert events[-1].data["answer"] == "Office policy"


async def test_each_tool_call_is_a_step_the_user_can_follow():
    async def documents(*_):
        return Part(plugin="documents", text="Quy chế [1]", citations=[{"number": 1}])

    async def weather(*_):
        return Part(plugin="weather", status="clarification", text="Bạn cần thời tiết ngày nào?")

    class Runtime:
        async def run(self, question, history, tools, call):
            await call("documents", {"query": "chi phí"})
            await call("weather", {"query": "Huế"})
            await call("weather", {"unexpected": "value"})
            return ""

    registry = Registry([plug("documents", documents, label="Tra cứu"), plug("weather", weather)])
    events = [e async for e in AgentChat(registry, Runtime()).stream("q", uuid4(), [])]
    steps = [e.data for e in events if e.kind == "step"]
    assert [(s["index"], s["state"]) for s in steps] == [
        (0, "running"),
        (0, "done"),
        (1, "running"),
        (1, "failed"),
        (2, "failed"),
    ]
    assert events[-1].data["metadata"]["steps"] == [
        {"label": "Tra cứu", "state": "done", "detail": "1 nguồn"},
        {"label": "weather", "state": "failed", "detail": "Bạn cần thời tiết ngày nào?"},
        {"label": "weather", "state": "failed", "detail": "Gọi sai tham số, đang thử lại"},
    ]


async def test_a_turn_that_called_tools_but_showed_nothing_says_so_instead_of_failing():
    async def context(*_):
        return Part(plugin="reader", text="Đã đọc.", context_data={"filename": "a.md"})

    class Runtime:
        async def run(self, question, history, tools, call):
            await call("reader", {"query": "a"})
            return ""

    service = AgentChat(Registry([plug("reader", context, label="Đọc tài liệu")]), Runtime())
    final = [e async for e in service.stream("q", uuid4(), [])][-1].data
    [part] = final["metadata"]["parts"]
    assert part["status"] == "unavailable" and "dừng lại trước khi tạo kết quả" in part["text"]
    assert final["metadata"]["steps"] == [
        {"label": "Đọc tài liệu", "state": "done", "detail": "a.md"}
    ]


async def test_prose_after_a_read_that_showed_nothing_is_the_answer():
    async def context(*_):
        return Part(plugin="reader", text="Đã đọc.", context_data={"filename": "a.md"})

    class Runtime:
        async def run(self, question, history, tools, call):
            await call("reader", {"query": "a"})
            return "Ba ngày làm việc."

    service = AgentChat(Registry([plug("reader", context, label="Đọc tài liệu")]), Runtime())
    final = [e async for e in service.stream("q", uuid4(), [])][-1].data
    [part] = final["metadata"]["parts"]
    assert part["text"] == "Ba ngày làm việc." and part["status"] != "unavailable"
