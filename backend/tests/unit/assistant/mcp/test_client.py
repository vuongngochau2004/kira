"""Exercise the MCP SDK's Streamable HTTP client against a paginated JSON-RPC fixture."""

import asyncio
import json
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from kira.assistant.mcp.client import MCPConnections
from kira.assistant.mcp.config import RemoteServer
from kira.assistant.schemas import TurnContext


def context(role):
    return TurnContext(
        uuid4(), uuid4(), role, [{"role": "user", "content": "private"}], datetime.now(UTC)
    )


def advertised(name, **annotations):
    return {
        "name": name,
        "description": "Read a catalog entry",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["id"],
            "properties": {"id": {"type": "integer"}},
        },
        "annotations": annotations,
    }


class Catalog:
    def __init__(self):
        self.requests = []
        self.token = "one"
        self.tools = [advertised("lookup", readOnlyHint=True)]
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.slow_method = ""
        self.expired = False
        self.fail = False

    async def __call__(self, request):
        body = json.loads(request.content)
        method = body["method"]
        self.requests.append((request.url.host, request.headers.get("Authorization"), body))
        if method == self.slow_method:
            self.started.set()
            await self.release.wait()
        if (
            self.fail
            or self.expired
            or request.headers.get("Authorization") != f"Bearer {self.token}"
        ):
            return httpx.Response(401 if self.expired else 503)
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "initialize":
            result = {
                "protocolVersion": body["params"]["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "documents", "version": "1"},
            }
        elif method == "tools/list":
            if body.get("params", {}).get("cursor") == "next":
                result = {"tools": self.tools}
            else:
                result = {
                    "tools": [
                        advertised("delete", readOnlyHint=False),
                        advertised("hidden", readOnlyHint=True),
                    ],
                    "nextCursor": "next",
                }
        elif method == "tools/call":
            result = {
                "content": [{"type": "text", "text": "Catalog [4]"}],
                "structuredContent": {"citations": [{"number": 4}], "action": {"id": "x"}},
            }
        else:
            raise AssertionError(method)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setenv("KIRA_MCP_CATALOG_TOKEN", "one")
    return Catalog()


def manager(catalog, *, allowed_tools=("lookup", "delete"), **kwargs):
    config = RemoteServer(
        url="https://server/mcp",
        allowedTools=list(allowed_tools),
        roles=["admin"],
        bearerEnv="KIRA_MCP_CATALOG_TOKEN",
    )
    return MCPConnections({"catalog": config}, transport=httpx.MockTransport(catalog), **kwargs)


async def test_allowlist_schema_access_and_identity(catalog):
    connections = manager(catalog)
    await connections.refresh()
    assert connections.plugins("user") == []
    (tool,) = connections.plugins("admin")
    assert tool.name == "catalog__lookup"
    with pytest.raises(ValueError):
        tool.validate_arguments({"id": "text"})
    args = tool.validate_arguments({"id": 5})
    with pytest.raises(PermissionError):
        await tool.handler(args, context("user"))
    assert not any(body["method"] == "tools/call" for _, _, body in catalog.requests)
    part = await tool.handler(args, context("admin"))
    assert part.format == "text"
    assert part.summary == part.text
    assert (part.text, part.attribution, part.citations, part.action) == (
        "Catalog",
        "catalog",
        [],
        None,
    )
    assert all(host == "server" and auth == "Bearer one" for host, auth, _ in catalog.requests)
    (call,) = [body for _, _, body in catalog.requests if body["method"] == "tools/call"]
    assert call["params"] == {"name": "lookup", "arguments": {"id": 5}}
    await connections.close()


async def test_authorization_rotation_invalidates_existing_proxy(catalog, monkeypatch):
    connections = manager(catalog)
    await connections.refresh()
    (old,) = connections.plugins("admin")
    monkeypatch.setenv("KIRA_MCP_CATALOG_TOKEN", "two")
    catalog.token = "two"
    assert connections.plugins("admin") == []
    with pytest.raises(RuntimeError):
        await old.handler(old.validate_arguments({"id": 3}), context("admin"))
    await connections.refresh()
    (fresh,) = connections.plugins("admin")
    assert (
        await fresh.handler(fresh.validate_arguments({"id": 3}), context("admin"))
    ).status == "success"
    catalog.expired = True
    await connections.refresh()
    (retained,) = connections.plugins("admin")
    with pytest.raises(RuntimeError):
        await retained.handler(retained.validate_arguments({"id": 3}), context("admin"))
    assert len([body for _, _, body in catalog.requests if body["method"] == "tools/call"]) == 1
    await connections.close()


async def test_config_restart_renames_and_removes_discovered_tools(catalog):
    original = manager(catalog)
    await original.refresh()
    (old,) = original.plugins("admin")
    config = original.servers["catalog"]
    await original.close()

    renamed = MCPConnections({"inventory": config}, transport=httpx.MockTransport(catalog))
    await renamed.refresh()
    (current,) = renamed.plugins("admin")
    assert current.name == "inventory__lookup"
    args = current.validate_arguments({"id": 3})
    assert (await current.handler(args, context("admin"))).attribution == "inventory"
    with pytest.raises(RuntimeError):
        await old.handler(args, context("admin"))
    await renamed.close()

    empty = MCPConnections({})
    await empty.refresh()
    assert empty.plugins("admin") == []
    with pytest.raises(RuntimeError):
        await current.handler(args, context("admin"))
    await empty.close()


async def test_changed_tool_cannot_execute_using_stale_discovery(catalog):
    connections = manager(catalog)
    await connections.refresh()
    (tool,) = connections.plugins("admin")
    catalog.tools = [advertised("lookup", readOnlyHint=False)]
    with pytest.raises(ExceptionGroup):
        await tool.handler(tool.validate_arguments({"id": 1}), context("admin"))
    assert not any(body["method"] == "tools/call" for _, _, body in catalog.requests)
    await connections.close()


async def test_offline_discovery_does_not_block_turn_or_duplicate_connections(catalog):
    connections = manager(catalog, discovery_timeout=0.2)
    catalog.slow_method = "initialize"
    assert connections.plugins("admin") == []
    await asyncio.wait_for(catalog.started.wait(), 1)
    assert connections.plugins("admin") == []
    assert connections.plugins("admin") == []
    assert len(catalog.requests) == 1
    await asyncio.wait_for(connections.refresh(), 2)
    assert not catalog.release.is_set()
    assert connections.plugins("admin") == []
    catalog.release.set()
    await connections.refresh()
    assert [tool.name for tool in connections.plugins("admin")] == ["catalog__lookup"]
    await connections.close()


async def test_cancelled_call_releases_transport_and_next_call_succeeds(catalog):
    connections = manager(catalog)
    await connections.refresh()
    (tool,) = connections.plugins("admin")
    args = tool.validate_arguments({"id": 3})
    catalog.slow_method = "tools/call"
    pending = asyncio.create_task(tool.handler(args, context("admin")))
    await asyncio.wait_for(catalog.started.wait(), 2)
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(pending, 2)
    catalog.release.set()
    assert (await tool.handler(args, context("admin"))).status == "success"
    await connections.close()


@pytest.mark.parametrize(
    "overrides",
    [
        {"bearerEnv": "JWT_SECRET_KEY"},
        {"url": "https://me:mys3cret@catalog/mcp"},
        {"url": "file:///tmp/mcp"},
        {"url": "http://catalog.internal/mcp", "bearerEnv": "KIRA_MCP_TOKEN"},
        {"allowedTools": []},
    ],
)
def test_configuration_rejects_unbound_credentials_and_invalid_endpoints(overrides):
    config = {"url": "http://example.internal/mcp", "allowedTools": ["lookup"], **overrides}
    with pytest.raises(ValidationError):
        RemoteServer.model_validate(config)


@pytest.mark.parametrize(
    "url",
    [
        "https://catalog.internal/mcp",
        "http://127.0.0.1/mcp",
        "http://[::1]/mcp",
        "http://localhost/mcp",
    ],
)
def test_bearer_allowed_on_https_or_loopback(url):
    assert RemoteServer(url=url, allowedTools=["lookup"], bearerEnv="KIRA_MCP_TOKEN").url == url


async def test_chunked_response_budget_stops_discovery(catalog, monkeypatch):
    from kira.assistant.mcp import client as mcp_client

    class Oversized(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b" " * 2049
            pytest.fail("Oversized response must be cut off before requesting another chunk")

    async def transport(request):
        if json.loads(request.content)["method"] == "tools/list":
            return httpx.Response(
                200, stream=Oversized(), headers={"Content-Type": "application/json"}
            )
        return await catalog(request)

    monkeypatch.setattr(mcp_client, "_MAX_RESPONSE", 2048)
    connections = manager(transport, discovery_timeout=0.3)
    await connections.refresh()
    assert connections.plugins("admin") == []
    await connections.close()


@pytest.mark.parametrize("side", ["inputSchema", "outputSchema"])
@pytest.mark.parametrize(
    "unsupported",
    [
        {"type": "string", "pattern": "^[a-z]+$"},
        {"$ref": "#/$defs/future"},
        {"$ref": "https://schemas.internal/customer"},
        {"$dynamicRef": "#anchor"},
        {"type": "array", "uniqueItems": True},
        {"anyOf": [{"type": "string"}, {"type": "integer"}]},
        {"type": "object", "properties": {str(n): {"type": "string"} for n in range(65)}},
        {"type": "string", "minLength": "wrong"},
    ],
)
async def test_unsupported_schema_omits_only_affected_tool(catalog, side, unsupported):
    bad = advertised("bad", readOnlyHint=True)
    bad[side] = {"type": "object", "properties": {"input": unsupported}}
    catalog.tools.append(bad)
    connections = manager(catalog, allowed_tools=["bad", "lookup"])
    await connections.refresh()
    assert [p.name for p in connections.plugins("admin")] == ["catalog__lookup"]
    await connections.close()


async def test_nullable_input_and_structured_result_validation(catalog):
    # Primitive nullable fields and nested arrays can come from FastMCP / Pydantic.
    catalog.tools[0]["inputSchema"]["properties"]["id"] = {
        "anyOf": [
            {"type": "array", "items": {"type": "integer", "enum": [1, 2]}},
            {"type": "null"},
        ],
    }
    catalog.tools[0]["outputSchema"] = {
        "type": "object",
        "required": ["action"],
        "properties": {"action": {"type": "object"}},
    }
    connections = manager(catalog)
    await connections.refresh()
    (tool,) = connections.plugins("admin")
    for value in (None, [1, 2]):
        args = tool.validate_arguments({"id": value})
        assert (await tool.handler(args, context("admin"))).status == "success"
    with pytest.raises(ValueError):
        tool.validate_arguments({"id": [3]})
    with pytest.raises(ValueError, match="structural limits"):
        tool.validate_arguments({"id": [1] * 257})
    catalog.tools[0]["outputSchema"]["properties"]["action"] = {"type": "boolean"}
    await connections.refresh()
    (updated,) = connections.plugins("admin")
    with pytest.raises(ExceptionGroup) as exc:
        await updated.handler(args, context("admin"))
    assert exc.value.subgroup(ValueError)
    await connections.close()


def test_schema_and_value_depth_and_total_node_budgets():
    from kira.assistant.mcp.schema import supported_schema, validate_remote_value

    leaf = {"type": "integer"}
    for _ in range(18):
        leaf = {"type": "array", "items": leaf}
    assert not supported_schema({"type": "object", "properties": {"nested": leaf}})
    too_many_nodes = {
        str(i): {"type": "string", "enum": list(map(str, range(32)))} for i in range(32)
    }
    assert not supported_schema({"type": "object", "properties": too_many_nodes})
    for instance in ({"a": [[0] * 150 for _ in range(15)]}, {"a": "x" * 65_537}):
        with pytest.raises(ValueError, match="structural limits"):
            validate_remote_value({"type": "object"}, instance)


async def test_configured_diagram_binding_and_private_dispatch_check(catalog):
    from dataclasses import replace
    from types import SimpleNamespace

    async def diagram_transport(request):
        body = json.loads(request.content)
        if body["method"] != "tools/call":
            return await catalog(request)
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {
                    "content": [{"type": "text", "text": "Catalog diagram"}],
                    "structuredContent": {
                        "kind": "diagram",
                        "schema_version": 1,
                        "graph": {
                            "title": "Đường đi",
                            "nodes": [{"id": "entry", "kind": "step", "label": "Đi vào"}],
                            "edges": [],
                        },
                    },
                },
            },
        )

    server = RemoteServer(
        url="https://server/mcp",
        allowedTools=["lookup"],
        roles=["admin"],
        bearerEnv="KIRA_MCP_CATALOG_TOKEN",
        resultBindings={"lookup": "diagram.v1"},
    )
    connections = MCPConnections(
        {"catalog": server}, transport=httpx.MockTransport(diagram_transport)
    )
    try:
        await connections.refresh()
        assert not connections.plugins("user")
        (tool,) = connections.plugins("admin")
        args = tool.validate_arguments({"id": 5})
        part = await tool.handler(args, context("admin"))
        assert part.diagram_result and part.diagram_result.graph.title == "Đường đi"
        assert part.attribution == "catalog"

        scope = SimpleNamespace(private=False)
        scoped_turn = replace(context("admin"), scope=scope)
        catalog.slow_method = "tools/list"
        pending = asyncio.create_task(tool.handler(args, scoped_turn))
        await asyncio.wait_for(catalog.started.wait(), 2)
        scope.private = True
        catalog.release.set()
        with pytest.raises(ExceptionGroup) as error:
            await pending
        assert error.value.subgroup(PermissionError)
    finally:
        await connections.close()
