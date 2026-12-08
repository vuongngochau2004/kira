"""Exercise chat through the native builtin and Streamable HTTP MCP transports."""

import json
from contextlib import asynccontextmanager
from dataclasses import asdict
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from mcp import ClientSession, types
from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.routing import Mount

from kira import deps
from kira.assistant.conversations import sse
from kira.assistant.events import AnswerEvent
from kira.capabilities.knowledge.citations import check_citations
from kira.capabilities.knowledge.search.schemas import SearchHit
from kira.config import Settings, settings


class DocumentAnswers:
    def __init__(self, documents):
        self.documents = documents
        self.calls = []

    async def stream(self, query, user_id, history):
        self.calls.append((query, user_id, history))
        hit = self.documents[user_id]
        answer, citations = check_citations(f"{hit.text} [1]", [hit])
        yield AnswerEvent("final", {"answer": answer, "citations": citations, "sources": [hit]})


def document(text, page):
    return SearchHit(
        id=str(uuid4()),
        document_id=str(uuid4()),
        filename="handbook.pdf",
        chunk_index=0,
        section=0,
        text=text,
        score=0.94,
        reranked=True,
        page_start=page,
        page_end=page,
        boxes=[{"page": page, "bbox": [10, 20, 100, 32]}],
    )


def hours_server(name, opens_at):
    server = FastMCP(name, stateless_http=True, json_response=True)

    @server.tool(annotations=types.ToolAnnotations(readOnlyHint=True))
    def hours(site: str) -> str:
        """Return the opening hours at this site."""
        return f"{site} opens at {opens_at}"

    return server


@asynccontextmanager
async def remote_catalog(monkeypatch):
    east, west = hours_server("East", "08:00"), hours_server("West", "10:00")
    app = Starlette(
        routes=[
            Mount("/east", app=east.streamable_http_app()),
            Mount("/west", app=west.streamable_http_app()),
        ]
    )
    config = {
        "facilities": {
            "url": "http://127.0.0.1:8100/east/mcp",
            "allowedTools": ["hours"],
            "roles": ["admin"],
        },
        "library": {"url": "http://127.0.0.1:8100/west/mcp", "allowedTools": ["hours"]},
    }
    monkeypatch.setenv("MCP_SERVERS", json.dumps(config))
    monkeypatch.setattr(settings, "mcp_servers", Settings().mcp_servers)
    transport = httpx.ASGITransport(app=app)

    async def dispatch(_transport, request):
        assert request.url.host == "127.0.0.1"
        return await transport.handle_async_request(request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", dispatch)
    deps.mcp_connections.cache_clear()
    manager = deps.mcp_connections()
    async with east.session_manager.run(), west.session_manager.run():
        try:
            await manager.refresh()
            yield
        finally:
            await manager.close()
            deps.mcp_connections.cache_clear()


@pytest.fixture
def chat(monkeypatch):
    admin, member = uuid4(), uuid4()
    hits = {admin: document("Office handbook", 3), member: document("Field handbook", 7)}
    answers = DocumentAnswers(hits)
    monkeypatch.setattr(deps, "answer_service", lambda: answers)
    monkeypatch.setattr(
        settings,
        "agent_plugins",
        "kira.capabilities.knowledge.plugin,kira.capabilities.weather.plugin",
    )
    deps.agent_registry.cache_clear()
    try:
        yield admin, member, answers
    finally:
        deps.agent_registry.cache_clear()


@pytest.fixture
def tool_calls(monkeypatch):
    native_calls = []
    send_request = ClientSession.send_request

    async def record_request(self, request, *args, **kwargs):
        if request.root.method == "tools/call":
            native_calls.append(request.root.params.name)
        return await send_request(self, request, *args, **kwargs)

    monkeypatch.setattr(ClientSession, "send_request", record_request)
    catalogs = []

    async def run(_runtime, question, history, tools, call):
        names = {tool["function"]["name"] for tool in tools}
        catalogs.append(names)
        assert (await call("documents", {"query": question}))["status"] == "success"
        assert (await call("weather", {"location": "Bergen"}))["status"] == "clarification"
        assert (await call("library__hours", {"site": "HQ"}))["status"] == "success"
        if "facilities__hours" in names:
            assert (await call("facilities__hours", {"site": "HQ"}))["status"] == "success"
        else:
            with pytest.raises(ValueError):
                await call("facilities__hours", {"site": "HQ"})
        return ""

    monkeypatch.setattr(deps.Runtime, "run", run)
    return catalogs, native_calls


async def test_chat_keeps_tool_origin_owner_and_history_across_turns(chat, tool_calls, monkeypatch):
    admin, member, answers = chat
    async with remote_catalog(monkeypatch):
        admin_chat = deps.chat_service("admin", uuid4())
        member_chat = deps.chat_service("user", uuid4())
        followup = [{"role": "user", "content": "Office policy?"}]
        turns = [
            (admin_chat, admin, "Office policy?", []),
            (member_chat, member, "Field policy?", []),
            (admin_chat, admin, "Which page?", followup),
        ]
        for service, owner, query, history in turns:
            final = [event async for event in service.stream(query, owner, history)][-1].data
            hit = answers.documents[owner]
            answer, citations = check_citations(f"{hit.text} [1]", [hit])
            assert final["sources"] == [asdict(hit)]  # evidence crosses MCP as JSON
            assert final["citations"] == citations
            assert final["answer"].startswith(answer)
            parts = {part["plugin"]: part for part in final["metadata"]["parts"]}
            assert parts["documents"]["text"] == answer
            assert parts["weather"]["status"] == "clarification"
            assert parts["library__hours"]["attribution"] == "library"
            assert "HQ opens at 10:00" in parts["library__hours"]["text"]
            if owner == admin:
                assert parts["facilities__hours"]["attribution"] == "facilities"
                assert "HQ opens at 08:00" in parts["facilities__hours"]["text"]
            else:
                assert "facilities__hours" not in parts
    catalogs, native = tool_calls
    user_tools = {"documents", "weather", "library__hours"}
    admin_tools = user_tools | {"facilities__hours"}
    assert catalogs == [admin_tools, user_tools, admin_tools]
    assert native.count("ask_documents") == native.count("get_weather") == 3
    assert native.count("hours") == 5
    assert answers.calls == [(query, owner, history) for _, owner, query, history in turns]


async def test_sse_saves_canonical_remote_parts_and_document_citations(
    chat, tool_calls, monkeypatch
):
    admin, _, answers = chat
    conv, msg = uuid4(), uuid4()
    save = AsyncMock(return_value=(conv, msg))
    monkeypatch.setattr(sse, "save_streamed_messages", save)
    monkeypatch.setattr(sse, "load_conversation_history", AsyncMock(return_value=[]))
    async with remote_catalog(monkeypatch):
        agent = deps.chat_service("admin", conv)
        query = "Office policy?"
        db = object()
        events = [
            json.loads(frame.removeprefix("data: "))
            async for frame in sse.stream_chat_events(query, admin, conv, db, agent)
        ]
    assert events[-1]["data"] == {"conversation_id": str(conv), "message_id": str(msg)}
    by_type = {event["type"]: event["data"] for event in events}
    assert by_type["citations"]["citations"][0]["chunk_id"] == answers.documents[admin].id
    assert [part["plugin"] for part in by_type["parts"]["parts"]] == [
        "documents",
        "weather",
        "library__hours",
        "facilities__hours",
    ]
    save.assert_awaited_once_with(
        conv,
        admin,
        query,
        [by_type["token"]["text"]],
        by_type["citations"]["citations"],
        {
            "parts_version": by_type["parts"]["version"],
            "parts": by_type["parts"]["parts"],
            "steps": [
                {"label": "Tra cứu pháp luật", "state": "done", "detail": "1 nguồn"},
                {
                    "label": "Thời tiết",
                    "state": "failed",
                    "detail": "Bạn muốn xem thời tiết ở Bergen thuộc quốc gia nào?",
                },
                {"label": "library__hours", "state": "done", "detail": ""},
                {"label": "facilities__hours", "state": "done", "detail": ""},
            ],
        },
        db,
    )
