"""Send authenticated chat requests through the real Harness and a configured HTTP MCP server."""

import asyncio
import json
import socket
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
import uvicorn
from mcp import types
from mcp.server.fastmcp import FastMCP

from kira import deps
from kira.assistant.conversations import sse
from kira.assistant.conversations.router import limit_chat_request
from kira.auth.repository import SqlAlchemyUserAccountRepository
from kira.auth.security import create_access_token
from kira.config import Settings, settings
from kira.db.models import User
from kira.db.session import get_session
from kira.main import create_app

pytestmark = pytest.mark.integration


@asynccontextmanager
async def catalog_endpoint(calls):
    catalog = FastMCP("Catalog", stateless_http=True, json_response=True)

    @catalog.tool(annotations=types.ToolAnnotations(readOnlyHint=True))
    def lookup(key: str) -> str:
        """Look up a catalog entry by location."""
        calls.append(key)
        return f"Catalog shelf 42 in {key}"

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = uvicorn.Config(catalog.streamable_http_app(), log_config=None, access_log=False)
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Catalog server did not start")
                    await asyncio.sleep(0.01)
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            await task


@asynccontextmanager
async def chat_client(monkeypatch, catalog_url, model_settings):
    config = {
        "catalog": {"url": catalog_url + "/mcp", "allowedTools": ["lookup"], "roles": ["admin"]},
        "offline": {"url": catalog_url + "/absent", "allowedTools": ["unknown"]},
    }
    monkeypatch.setenv("MCP_SERVERS", json.dumps(config))
    monkeypatch.setattr(settings, "mcp_servers", Settings().mcp_servers)
    for key in ("llm_base_url", "llm_api_key", "llm_model"):
        monkeypatch.setattr(settings, key, getattr(model_settings, key))
    monkeypatch.setattr(settings, "jwt_secret_key", "test-only-harness-chat-signing-key")
    monkeypatch.setattr(
        settings,
        "agent_plugins",
        "kira.capabilities.knowledge.plugin,kira.capabilities.weather.plugin",
    )
    users = {role: User(id=uuid4(), role=role) for role in ("admin", "user")}
    by_id = {str(user.id): user for user in users.values()}

    async def get_user(_repository, user_id):
        return by_id.get(user_id)

    monkeypatch.setattr(SqlAlchemyUserAccountRepository, "get_active_by_id", get_user)
    monkeypatch.setattr(sse, "save_streamed_messages", AsyncMock(return_value=(uuid4(), uuid4())))
    app = create_app()
    app.dependency_overrides[get_session] = lambda: None
    app.dependency_overrides[limit_chat_request] = lambda: None
    deps.mcp_connections.cache_clear()
    deps.agent_registry.cache_clear()
    manager = deps.mcp_connections()
    try:
        await manager.refresh()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://kira.test"
        ) as client:
            yield client, users
    finally:
        await manager.close()
        deps.mcp_connections.cache_clear()
        deps.agent_registry.cache_clear()
        deps.answer_service.cache_clear()
        deps.get_llm.cache_clear()


async def stream(client, user):
    token = create_access_token({"sub": str(user.id)})
    response = await client.post(
        "/api/v1/chat/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "Tra catalog cho Oslo"},
    )
    response.raise_for_status()
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    assert events[-1]["type"] == "done", events
    return {event["type"]: event["data"] for event in events}


async def test_chat_route_exposes_and_calls_only_authorized_remote_tool(model, monkeypatch):
    requests, model_settings = model
    calls = []
    async with (
        catalog_endpoint(calls) as url,
        chat_client(monkeypatch, url, model_settings) as (client, users),
    ):
        unauthenticated = await client.post("/api/v1/chat/stream", json={"message": "hello"})
        assert unauthenticated.status_code == 401
        assert not requests
        admin = await stream(client, users["admin"])
        admin_requests = requests.copy()
        requests.clear()
        member = await stream(client, users["user"])

    builtin = {"mcp__kira__documents", "mcp__kira__weather"}
    assert len(admin_requests) == 2
    assert len(requests) == 1
    for payload in admin_requests:
        assert {tool["function"]["name"] for tool in payload["tools"]} == builtin | {
            "mcp__kira__catalog__lookup"
        }
    assert {tool["function"]["name"] for tool in requests[0]["tools"]} == builtin
    assert any(message["role"] == "tool" for message in admin_requests[1]["messages"])
    assert calls == ["Oslo"]
    assert admin["token"]["text"] == "Catalog shelf 42 in Oslo"
    assert admin["parts"]["parts"][0]["plugin"] == "catalog__lookup"
    assert admin["parts"]["parts"][0]["attribution"] == "catalog"
    assert admin["citations"]["citations"] == []
    assert member["token"]["text"] == "Câu trả lời trực tiếp."
    assert member["parts"]["parts"][0]["plugin"] == "agent"
