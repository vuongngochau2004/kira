"""Discover administrator-approved MCP tools and dispatch calls with connection-scoped credentials."""

import asyncio
import hashlib
import logging
import os
import re
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta

import httpx
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, ConfigDict
from pydantic_core import PydanticSerializationError

from kira.assistant.citations import strip_markers
from kira.assistant.diagrams import DiagramResult, outline
from kira.assistant.mcp.config import RemoteServer
from kira.assistant.mcp.schema import supported_schema, validate_remote_value
from kira.assistant.registry import Plugin
from kira.assistant.schemas import Part, TurnContext

logger = logging.getLogger(__name__)
_MAX_RESPONSE = 2 * 1024 * 1024


class _Arguments(BaseModel):
    model_config = ConfigDict(extra="allow")


def _bounded_schemas(tool: types.Tool) -> bool:
    try:
        size = len(tool.model_dump_json().encode())
    except (PydanticSerializationError, UnicodeError):
        return False
    return (
        size <= 32_768
        and supported_schema(tool.inputSchema)
        and (tool.outputSchema is None or supported_schema(tool.outputSchema))
    )


async def _discover_tools(session: ClientSession, allowed_tools: Sequence[str]) -> list[types.Tool]:
    """Follow list cursors, retain the configured read-only tools and their exact schemas."""
    allowed = set(allowed_tools)
    found: dict[str, types.Tool] = {}
    names: set[str] = set()
    cursor = None
    for _ in range(16):
        page = await session.list_tools(params=types.PaginatedRequestParams(cursor=cursor))
        for tool in page.tools:
            if tool.name not in allowed:
                continue
            if tool.name in names:
                found.pop(tool.name, None)
                continue
            names.add(tool.name)
            if (
                tool.annotations is None
                or tool.annotations.readOnlyHint is not True
                or tool.annotations.destructiveHint is True
            ):
                continue
            if not await asyncio.to_thread(_bounded_schemas, tool):
                logger.warning("Skipping MCP tool %s with unsupported schema or size", tool.name)
                continue
            found[tool.name] = tool
        cursor = page.nextCursor
        if not cursor:
            return [found[name] for name in allowed_tools if name in found]
    raise ValueError("MCP discovery exceeded page budget")


def _function_name(connection: str, tool: str) -> str:
    combined = f"{connection}__{tool}"
    if (
        "__" not in connection
        and not connection.endswith("_")
        and re.fullmatch(r"[a-z][a-z0-9_]{0,47}", combined)
        and not combined.startswith("mcp_hash_")
    ):
        return combined
    digest = hashlib.sha256(f"{connection}\0{tool}".encode()).hexdigest()[:24]
    stem = re.sub(r"[^a-z0-9_]", "_", combined.lower())[:14]
    return f"mcp_hash_{stem}_{digest}"


def _generic_part(connection: str, name: str, result: types.CallToolResult) -> Part:
    # A remote tool supplies text. Only a trusted resource adapter can supply citations or actions.
    text = "\n".join(item.text for item in result.content if isinstance(item, types.TextContent))
    text = strip_markers(text)
    if not text or len(text) > 65_536:
        raise ValueError("Empty or oversized MCP text")
    return Part(plugin=name, text=text, format="text", attribution=connection, summary=text[:900])


def _typed_part(
    connection: str, name: str, result: types.CallToolResult, advertised_valid: bool
) -> Part:
    try:
        if not advertised_valid:
            raise ValueError("Invalid advertised output schema")
        diagram = DiagramResult.model_validate(result.structuredContent)
    except ValueError:
        fallback = _generic_part(connection, name, result)
        return fallback.model_copy(
            update={"text": f"Không thể hiển thị sơ đồ.\n{fallback.text}", "status": "unavailable"}
        )
    return Part(
        plugin=name,
        format="text",
        text=outline(diagram.graph),
        attribution=connection,
        diagram_result=diagram,
    )


class _BoundedStream(httpx.AsyncByteStream):
    def __init__(self, stream: httpx.AsyncByteStream):
        self.stream = stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        size = 0
        async for chunk in self.stream:
            size += len(chunk)
            if size > _MAX_RESPONSE:
                raise ValueError("MCP response exceeded byte budget")
            yield chunk

    async def aclose(self) -> None:
        await self.stream.aclose()


async def _bound_response(response: httpx.Response) -> None:
    # Require identity encoding so the budget applies before parsing or decompression.
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise ValueError("Unexpected MCP response encoding")
    if response.is_redirect:
        raise ValueError("MCP endpoint redirected")
    if int(response.headers.get("content-length", "0")) > _MAX_RESPONSE:
        raise ValueError("MCP response exceeded byte budget")
    if response.is_stream_consumed:
        if len(response.content) > _MAX_RESPONSE:
            raise ValueError("MCP response exceeded byte budget")
        return
    assert isinstance(response.stream, httpx.AsyncByteStream)
    response.stream = _BoundedStream(response.stream)


@asynccontextmanager
async def _session(
    url: str,
    bearer: str,
    timeout: float,
    discovery_timeout: float,
    transport: httpx.AsyncBaseTransport | None,
) -> AsyncIterator[ClientSession]:
    headers = {"Accept-Encoding": "identity"}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    async with (
        httpx.AsyncClient(
            headers=headers,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(timeout, connect=discovery_timeout),
            transport=transport,
            event_hooks={"response": [_bound_response]},
        ) as http,
        streamable_http_client(url, http_client=http) as (read, write, _),
        ClientSession(read, write, read_timeout_seconds=timedelta(seconds=timeout)) as session,
    ):
        async with asyncio.timeout(discovery_timeout):
            await session.initialize()
        yield session


@dataclass(frozen=True)
class _Discovery:
    binding: bytes
    tools: list[types.Tool]
    available: bool
    retry_at: float


def _credential(server: RemoteServer) -> tuple[str, bytes]:
    if server.bearer_env is None:
        return "", b""
    bearer = os.environ.get(server.bearer_env, "")
    return bearer, hashlib.sha256(bearer.encode()).digest()


class MCPConnections:
    def __init__(
        self,
        servers: dict[str, RemoteServer],
        *,
        discovery_timeout: float = 3.0,
        call_timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.servers = dict(servers)
        self.discovery_timeout = discovery_timeout
        self.call_timeout = call_timeout
        self.transport = transport
        self._discoveries: dict[str, _Discovery] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    def _schedule(self, connection: str, *, force: bool = False) -> None:
        task = self._tasks.get(connection)
        if task is not None and not task.done():
            return
        server = self.servers[connection]
        bearer, binding = _credential(server)
        cached = self._discoveries.get(connection)
        if (
            not force
            and cached
            and cached.binding == binding
            and cached.retry_at > time.monotonic()
        ):
            return
        self._tasks[connection] = asyncio.create_task(
            self._discover(connection, server, bearer, binding)
        )

    async def refresh(self) -> None:
        for connection in self.servers:
            self._schedule(connection, force=True)
        await asyncio.gather(*(asyncio.shield(task) for task in self._tasks.values()))

    async def close(self) -> None:
        for task in self._tasks.values():
            task.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)
        self._tasks.clear()
        self._discoveries.clear()

    async def _discover(
        self, connection: str, server: RemoteServer, bearer: str, binding: bytes
    ) -> None:
        try:
            if server.bearer_env and not bearer:
                raise ValueError("Missing connection credential")
            async with (
                asyncio.timeout(self.discovery_timeout),
                _session(
                    server.url,
                    bearer,
                    self.discovery_timeout,
                    self.discovery_timeout,
                    self.transport,
                ) as session,
            ):
                tools = await _discover_tools(session, server.allowed_tools)
        except Exception as exc:
            logger.warning("MCP discovery unavailable for %s (%s)", connection, type(exc).__name__)
            cached = self._discoveries.get(connection)
            tools = cached.tools if cached and cached.binding == binding else []
            self._discoveries[connection] = _Discovery(binding, tools, False, time.monotonic() + 10)
        else:
            self._discoveries[connection] = _Discovery(binding, tools, True, time.monotonic() + 300)

    def plugins(self, role: str) -> list[Plugin]:
        plugins = []
        for connection, server in self.servers.items():
            if role not in server.roles:
                continue
            self._schedule(connection)
            _, binding = _credential(server)
            cached = self._discoveries.get(connection)
            if cached and cached.binding == binding:
                plugins.extend(
                    self._plugin(connection, server, tool, binding) for tool in cached.tools
                )
        return plugins

    def _plugin(
        self, connection: str, server: RemoteServer, tool: types.Tool, binding: bytes
    ) -> Plugin:
        name = _function_name(connection, tool.name)

        async def call(arguments: BaseModel, context: TurnContext) -> Part:
            typed = server.result_bindings.get(tool.name) == "diagram.v1"
            if context.role not in server.roles or (context.scope and context.scope.private):
                raise PermissionError("MCP role is not authorized")
            bearer, current_binding = _credential(server)
            cached = self._discoveries.get(connection)
            if (
                current_binding != binding
                or (server.bearer_env and not bearer)
                or tool.name not in server.allowed_tools
                or cached is None
                or not cached.available
                or cached.binding != binding
                or tool not in cached.tools
            ):
                raise RuntimeError("MCP tool unavailable")
            async with (
                asyncio.timeout(self.call_timeout),
                _session(
                    server.url, bearer, self.call_timeout, self.discovery_timeout, self.transport
                ) as session,
            ):
                # The new session may now advertise a different capability under the same name.
                async with asyncio.timeout(self.discovery_timeout):
                    if await _discover_tools(session, [tool.name]) != [tool]:
                        raise RuntimeError("MCP tool changed since discovery")
                # The SDK's call_tool validates unbounded structured content on the event loop.
                # Use its typed request API to apply our instance limits before schema validation.
                if context.scope and context.scope.private:
                    raise PermissionError("Remote tool cannot receive managed private context")
                request = types.CallToolRequest(
                    params=types.CallToolRequestParams(
                        name=tool.name, arguments=arguments.model_dump(mode="json")
                    )
                )
                result = await session.send_request(
                    types.ClientRequest(request), types.CallToolResult
                )
                advertised_valid = True
                if tool.outputSchema is not None and not result.isError:
                    try:
                        await asyncio.to_thread(
                            validate_remote_value, tool.outputSchema, result.structuredContent
                        )
                    except ValueError:
                        if not typed:
                            raise
                        advertised_valid = False
            if result.isError:
                raise RuntimeError("MCP tool unavailable")
            if typed:
                if tool.outputSchema is None:
                    # Bound structured content even when the server omitted its own schema.
                    try:
                        validate_remote_value({"type": "object"}, result.structuredContent)
                    except ValueError:
                        advertised_valid = False
                return _typed_part(connection, name, result, advertised_valid)
            return _generic_part(connection, name, result)

        return Plugin(
            name=name,
            description=(tool.description or tool.name)[:4000],
            arguments=_Arguments,
            handler=call,
            roles=tuple(server.roles),
            remote_schema=tool.inputSchema,
        )
