import asyncio
from dataclasses import asdict, replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from kira.assistant.mcp.builtin import bind_builtin, builtin_part, builtin_session
from kira.assistant.schemas import TurnContext
from kira.capabilities.knowledge import plugin as documents
from kira.capabilities.knowledge.answer import AnswerQuestion
from kira.capabilities.knowledge.search.schemas import SearchHit
from kira.capabilities.weather import plugin as weather

NOW = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)


def turn(role="user"):
    return TurnContext(uuid4(), uuid4(), role, [{"role": "user", "content": "Lịch công tác"}], NOW)


def source(page):
    return SearchHit(
        id=str(uuid4()),
        document_id=str(uuid4()),
        filename="lich.pdf",
        text=f"Lịch trang {page}.",
        chunk_index=0,
        section=0,
        score=1,
        reranked=True,
        page_start=page,
        page_end=page,
        boxes=[{"page": page, "bbox": [11, 12, 56, 40]}],
    )


async def test_documents_connections_bind_owner_and_history_outside_tool_schema():
    first = turn()
    second = replace(turn("admin"), history=[{"role": "user", "content": "Lịch đào tạo"}])
    hits = {first.user_id: source(2), second.user_id: source(7)}
    search = SimpleNamespace(
        execute=AsyncMock(side_effect=lambda query, owner, limit: [hits[owner]])
    )

    async def stream(messages, max_tokens):
        yield f"{messages[1]['content']} [1]."

    llm = SimpleNamespace(complete=AsyncMock(return_value="Lịch công tác năm nay"), stream=stream)
    plugin = documents.create_workflow(AnswerQuestion(search, llm, min_score=0.1))

    async def ask(context):
        async with builtin_session(documents.SERVER, plugin, context) as session:
            (tool,) = (await session.list_tools()).tools
            assert tool.name == "ask_documents" and tool.annotations.readOnlyHint
            assert set(tool.inputSchema["properties"]) == {"query"}
            assert tool.inputSchema["additionalProperties"] is False
            forged = await session.call_tool(
                tool.name, {"query": "Ở đâu?", "user_id": str(first.user_id)}
            )
            assert forged.isError
            result = await session.call_tool(
                tool.name, {"query": "Ở đâu?"}, meta={"user_id": str(first.user_id), "history": []}
            )
            assert not result.isError
            wire = result.structuredContent
            assert set(wire) == {"answer", "status", "citations", "sources", "summary"}
            part = builtin_part(documents.SERVER, "documents", wire)
            hit = hits[context.user_id]
            assert part.text == part.summary == f"{context.history[0]['content']} [1]."
            assert part.evidence == [asdict(hit)]  # evidence crosses MCP as JSON
            assert part.citations[0]["document_id"] == hit.document_id
            assert part.citations[0]["page_start"] == hit.page_start
            assert part.citations[0]["boxes"] == hit.boxes

    await asyncio.gather(ask(first), ask(second))
    assert search.execute.await_count == llm.complete.await_count == 2
    for context in (first, second):
        search.execute.assert_any_await("Lịch công tác năm nay", context.user_id, limit=6)


async def test_documents_permissions_apply_to_discovery_and_direct_call():
    plugin = replace(documents.create_workflow(None), roles=("admin",))
    async with builtin_session(documents.SERVER, plugin, turn()) as session:
        assert (await session.list_tools()).tools == []
        denied = await session.call_tool(
            "ask_documents", {"query": "policy"}, meta={"role": "admin"}
        )
        assert denied.isError
        assert denied.structuredContent is None


async def test_upstream_failure_is_an_mcp_error_without_private_context():
    search = SimpleNamespace(execute=AsyncMock(side_effect=RuntimeError("private backend address")))
    plugin = documents.create_workflow(AnswerQuestion(search, None, min_score=0.1))
    async with builtin_session(documents.SERVER, plugin, replace(turn(), history=[])) as session:
        result = await session.call_tool("ask_documents", {"query": "policy"})
        assert result.isError
        assert result.content[0].text == "Workflow unavailable"


async def test_weather_returns_attributed_forecast_and_only_sends_provider_parameters():
    requests = []

    def forecast(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "current_units": {"time": "unixtime", "temperature_2m": "°C"},
                "current": {"time": int(NOW.timestamp()), "temperature_2m": 4, "weather_code": 0},
            },
        )

    plugin = weather.create_workflow(
        SimpleNamespace(app_env="test", egress_allowed_hosts="", agent_weather_timeout_seconds=2),
        client_factory=lambda **kwargs: httpx.AsyncClient(
            transport=httpx.MockTransport(forecast), **kwargs
        ),
    )
    bound = bind_builtin(weather.SERVER, plugin)
    assert bound.validate_arguments({"location": "Oslo"}).model_dump() == {
        "location": "Oslo",
        "when": "current",
    }
    context = turn()
    async with builtin_session(weather.SERVER, plugin, context) as session:
        (tool,) = (await session.list_tools()).tools
        assert tool.name == "get_weather" and tool.annotations.readOnlyHint
        assert set(tool.inputSchema["properties"]) == {"location", "when"}
        failed = await session.call_tool("ask_documents", {"query": "policy"})
        assert failed.isError
        result = await session.call_tool("get_weather", {"location": "Oslo", "when": "current"})
        assert not result.isError
        assert set(result.structuredContent) == {"forecast", "status", "attribution"}
        part = builtin_part(weather.SERVER, "weather", result.structuredContent)
        assert part.status == "success"
        assert part.attribution == "Open-Meteo"
        assert "Oslo" in part.text and "4 °C" in part.text
    (request,) = requests
    assert request.url.host == "api.open-meteo.com"
    assert set(request.url.params) == {
        "latitude",
        "longitude",
        "temperature_unit",
        "current",
        "timeformat",
    }
    assert request.content == b""
    assert "authorization" not in request.headers


async def test_bound_alias_keeps_schema_and_propagates_cancellation_to_workflow():
    started, stopped = asyncio.Event(), asyncio.Event()

    async def blocking(args, context):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    plugin = replace(documents.create_workflow(None), handler=blocking, roles=("admin",))
    bound = bind_builtin(documents.SERVER, plugin, name="handbooks")
    assert bound.name == "handbooks"
    assert bound.roles == plugin.roles
    assert bound.label == plugin.label
    assert bound.spec()["function"]["parameters"] == plugin.spec()["function"]["parameters"]
    args = bound.validate_arguments({"query": "Lịch công tác"})
    with pytest.raises(PermissionError):
        await bound.handler(args, turn())
    task = asyncio.create_task(bound.handler(args, turn("admin")))
    await asyncio.wait_for(started.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped.is_set()
