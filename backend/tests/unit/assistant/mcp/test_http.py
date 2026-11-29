from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from kira.assistant.events import AnswerEvent
from kira.assistant.mcp import router
from kira.auth import rate_limit
from kira.auth.repository import SqlAlchemyUserAccountRepository
from kira.auth.security import create_access_token, create_refresh_token
from kira.capabilities.knowledge.answer import AnswerQuestion
from kira.capabilities.knowledge.search.schemas import SearchHit
from kira.config import settings
from kira.db.models import User
from kira.main import create_app


def http_client(app, token=None):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://kira",
        headers={"Authorization": f"Bearer {token}"} if token else {},
    )


@asynccontextmanager
async def session(app, resource, token):
    async with (
        http_client(app, token) as http,
        streamable_http_client(f"http://kira/mcp/{resource}", http_client=http) as (read, write, _),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        yield client


@pytest.fixture
def account_store(monkeypatch):
    accounts = {}
    lookups = []

    async def lookup(_repository, uid):
        lookups.append(uid)
        return accounts.get(UUID(uid))

    monkeypatch.setattr(SqlAlchemyUserAccountRepository, "get_active_by_id", lookup)
    monkeypatch.setattr(rate_limit, "_check_limit", AsyncMock())
    return accounts, lookups


async def test_mcp_http_binds_active_account_on_every_request_and_keeps_tools_separate(
    monkeypatch, account_store
):
    accounts, lookups = account_store
    first, second = uuid4(), uuid4()
    accounts.update({uid: User(id=uid, role="user", is_active=True) for uid in (first, second)})

    class Answers:
        async def stream(self, _query, user_id, history):
            assert history == []
            yield AnswerEvent("final", {"answer": str(user_id), "sources": [], "citations": []})

    monkeypatch.setattr(router, "answer_service", Answers)
    monkeypatch.setattr(
        settings,
        "agent_plugins",
        "kira.capabilities.knowledge.plugin,kira.capabilities.weather.plugin",
    )
    app = create_app()

    for uid in (first, second):
        token = create_access_token({"sub": str(uid)})
        async with session(app, "documents", token) as client:
            (tool,) = (await client.list_tools()).tools
            assert tool.name == "ask_documents" and set(tool.inputSchema["properties"]) == {"query"}
            result = await client.call_tool(
                tool.name, {"query": "Owner?"}, meta={"user_id": str(first)}
            )
            assert not result.isError
            assert result.structuredContent["answer"] == str(uid)
        assert lookups.count(str(uid)) >= 3

    token = create_access_token({"sub": str(second)})
    monkeypatch.setattr(router, "answer_service", lambda: pytest.fail("Weather initialized RAG"))
    async with session(app, "weather", token) as client:
        (tool,) = (await client.list_tools()).tools
        assert tool.name == "get_weather"
        result = await client.call_tool(tool.name, {"location": "Bergen"})
        assert result.structuredContent["status"] == "clarification"
    del accounts[second]
    async with http_client(app, token) as http:
        assert (await http.post("/mcp/weather", json={})).status_code == 401


async def test_mcp_http_requires_explicit_bearer_valid_origin_and_enabled_resource(
    monkeypatch, account_store
):
    accounts, lookups = account_store
    uid = uuid4()
    accounts[uid] = User(id=uid, role="user", is_active=True)
    token = create_access_token({"sub": str(uid)})
    monkeypatch.setattr(settings, "agent_plugins", "kira.capabilities.knowledge.plugin")
    app = create_app()
    async with http_client(app) as http:
        http.cookies.set("access_token", token)
        for invalid in (
            None,
            "bad",
            create_refresh_token({"sub": str(uid)}),
            create_access_token({"sub": str(uid)}, expires_delta=timedelta(seconds=-60)),
        ):
            response = await http.post(
                "/mcp/documents",
                json={},
                headers=({"Authorization": f"Bearer {invalid}"} if invalid else {}),
            )
            assert response.status_code == 401
            assert response.headers["www-authenticate"] == "Bearer"
        denied = await http.post(
            "/mcp/documents",
            json={},
            headers={"Authorization": f"Bearer {token}", "Origin": "https://foreign.example"},
        )
        assert denied.status_code == 403
        assert (await http.post("/mcp/weather", json={})).status_code == 404
    assert lookups == []


@pytest.mark.parametrize(
    ("reply", "status"), [("Theo quy chế [2].", "success"), ("Có thể.", "missing")]
)
async def test_documents_http_returns_only_cited_passages(
    monkeypatch, account_store, reply, status
):
    accounts, _ = account_store
    uid = uuid4()
    accounts[uid] = User(id=uid, role="user", is_active=True)
    cited = SearchHit(
        id=str(uuid4()),
        document_id=str(uuid4()),
        filename="quy-che.pdf",
        chunk_index=1,
        section=1,
        text="Cited policy passage",
        score=1,
        reranked=True,
        page_start=5,
        page_end=5,
        boxes=[{"page": 5, "bbox": [10, 20, 48, 33]}],
    )
    uncited = replace(cited, id=str(uuid4()), text="Private uncited retrieval passage")
    search = SimpleNamespace(execute=AsyncMock(return_value=[uncited, cited]))

    async def stream(messages, max_tokens):
        yield reply

    service = AnswerQuestion(search, SimpleNamespace(stream=stream), min_score=0.1)
    monkeypatch.setattr(router, "answer_service", lambda: service)
    monkeypatch.setattr(settings, "agent_plugins", "kira.capabilities.knowledge.plugin")
    async with session(create_app(), "documents", create_access_token({"sub": str(uid)})) as client:
        result = await client.call_tool("ask_documents", {"query": "Quy chế?"})

    assert not result.isError
    wire = result.structuredContent
    assert set(wire) == {"answer", "status", "citations"}
    assert wire["status"] == status
    assert result.content[0].text == wire["answer"]
    assert (
        uncited.text not in result.model_dump_json() and uncited.id not in result.model_dump_json()
    )
    if status == "success":
        assert wire["answer"] == reply
        (ref,) = wire["citations"]
        assert (ref["number"], ref["chunk_id"], ref["document_id"]) == (
            2,
            cited.id,
            cited.document_id,
        )
        assert (ref["text"], ref["page_start"], ref["boxes"]) == (cited.text, 5, cited.boxes)
    else:
        assert wire["citations"] == []
        assert cited.text not in result.model_dump_json()
    search.execute.assert_awaited_once_with("Quy chế?", uid, limit=6)
