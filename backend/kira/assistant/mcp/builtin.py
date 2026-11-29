"""In-process MCP resources. Only the host supplies the authenticated turn context."""

import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from uuid import UUID

from mcp import ClientSession, types
from mcp.server import Server
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import BaseModel

from kira.assistant.diagrams import DiagramResult, diagram_schema
from kira.assistant.errors import ContextUnavailableError
from kira.assistant.registry import Plugin
from kira.assistant.schemas import Part, TurnContext

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BuiltinServer:
    """One capability's in-process MCP server and the wire shape of its answer results.

    Diagram and turn-context results have a host-defined shape; ``encode`` and ``decode``
    cover the capability's own answers (``include_host_context`` adds fields kept off HTTP).
    """

    name: str
    encode: Callable[[Part, bool], dict] | None = None
    decode: Callable[[str, dict], Part] | None = None


def _domain_result(server: BuiltinServer, part: Part, *, include_host_context: bool) -> dict:
    if part.diagram_result is not None:
        return part.diagram_result.model_dump(mode="json", by_alias=True)
    if part.context_data is not None:
        if not include_host_context:
            raise ValueError("Turn context is private")
        return {"text": part.text, "status": part.status, "context": part.context_data}
    if server.encode is None:
        raise ValueError("The built-in server has no answer results")
    return server.encode(part, include_host_context)


def builtin_part(server: BuiltinServer, plugin_name: str, content: dict | None) -> Part:
    if not content or server.decode is None:
        raise ValueError("Missing structured MCP result")
    return server.decode(plugin_name, content)


def _tool_definition(plugin: Plugin) -> types.Tool:
    if plugin.effect != "read" or plugin.native_name is None:
        raise ValueError("A built-in MCP resource requires a named read-only workflow")
    return types.Tool(
        name=plugin.native_name,
        description=plugin.description,
        inputSchema=plugin.spec()["function"]["parameters"],
        outputSchema=diagram_schema() if plugin.diagram_basis else None,
        annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False),
    )


def create_builtin_server(
    resource: BuiltinServer,
    plugin: Plugin | tuple[Plugin, ...],
    context: TurnContext,
    *,
    include_host_context: bool = False,
) -> Server:
    """Bind one domain's enabled workflows to one authenticated connection."""
    server = Server(f"{resource.name}-server")
    plugins = (plugin,) if isinstance(plugin, Plugin) else plugin
    definitions = [(entry, _tool_definition(entry)) for entry in plugins]
    bindings = {definition.name: (entry, definition) for entry, definition in definitions}
    if len(bindings) != len(plugins):
        raise ValueError("Duplicate native MCP tool name")

    def authorized(entry: Plugin) -> bool:
        return (
            isinstance(context.user_id, UUID)
            and context.role in entry.roles
            and (entry.context_kind is None or include_host_context)
        )

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [tool for entry, tool in bindings.values() if authorized(entry)]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> types.CallToolResult:
        binding = bindings.get(name)
        if binding is None or not authorized(binding[0]):
            raise ValueError("Tool unavailable")
        entry = binding[0]
        args = entry.validate_arguments(arguments)
        try:
            part = await entry.handler(args, context)
            if part.plugin != entry.name or part.action is not None or part.diagram is not None:
                raise ValueError("Unexpected workflow result")
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=part.text)],
                structuredContent=_domain_result(
                    resource, part, include_host_context=include_host_context
                ),
            )
        except ContextUnavailableError as exc:
            if include_host_context and entry.context_kind:
                return types.CallToolResult(
                    content=[types.TextContent(type="text", text=str(exc))],
                    structuredContent={
                        "text": str(exc),
                        "status": "missing",
                        "context": {"reason": str(exc)},
                    },
                )
            raise RuntimeError("Workflow unavailable") from None
        except Exception as exc:
            logger.warning("MCP resource %s failed (%s)", resource.name, type(exc).__name__)
            raise RuntimeError("Workflow unavailable") from None

    return server


def builtin_session(
    resource: BuiltinServer, plugin: Plugin | tuple[Plugin, ...], context: TurnContext
) -> AbstractAsyncContextManager[ClientSession]:
    return create_connected_server_and_client_session(
        create_builtin_server(resource, plugin, context, include_host_context=True)
    )


def bind_builtin(
    resource: BuiltinServer,
    plugin: Plugin,
    *,
    name: str | None = None,
    siblings: tuple[Plugin, ...] = (),
) -> Plugin:
    public_name = plugin.name if name is None else name
    definition = _tool_definition(plugin)

    async def invoke(arguments: BaseModel, context: TurnContext) -> Part:
        if context.role not in plugin.roles:
            raise PermissionError("MCP role is not authorized")
        async with builtin_session(resource, siblings or plugin, context) as session:
            if definition not in (await session.list_tools()).tools:
                raise RuntimeError("Built-in MCP tool unavailable")
            result = await session.call_tool(
                definition.name, arguments.model_dump(mode="json", by_alias=True)
            )
        if result.isError:
            raise RuntimeError("MCP tool unavailable")
        if plugin.diagram_basis:
            return Part(
                plugin=public_name,
                format="text",
                text="\n".join(c.text for c in result.content if isinstance(c, types.TextContent)),
                diagram_result=DiagramResult.model_validate(result.structuredContent),
            )
        if plugin.context_kind is not None:
            content = result.structuredContent or {}
            return Part(
                plugin=public_name,
                text=content["text"],
                status=content["status"],
                context_data=content["context"],
            )
        return builtin_part(resource, public_name, result.structuredContent)

    return replace(plugin, name=public_name, handler=invoke)
