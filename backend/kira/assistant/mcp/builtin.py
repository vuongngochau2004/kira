"""In-process MCP resources. Only the host supplies the authenticated turn context."""

import logging
from contextlib import AbstractAsyncContextManager
from dataclasses import asdict, replace
from typing import Literal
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

type BuiltinResource = Literal["documents", "weather", "diagrams"]
_TOOL_NAMES = {"documents": "ask_documents", "weather": "get_weather"}


def _domain_result(resource: BuiltinResource, part: Part, *, include_host_context: bool) -> dict:
    if part.diagram_result is not None:
        return part.diagram_result.model_dump(mode="json", by_alias=True)
    if part.context_data is not None:
        if not include_host_context:
            raise ValueError("Turn context is private")
        return {"text": part.text, "status": part.status, "context": part.context_data}
    if resource == "documents":
        result = {"answer": part.text, "status": part.status, "citations": part.citations}
        if include_host_context:
            result.update(
                sources=[asdict(source) for source in part.evidence], summary=part.summary
            )
        return result
    return {"forecast": part.text, "status": part.status, "attribution": part.attribution}


def builtin_part(resource: BuiltinResource, plugin_name: str, content: dict | None) -> Part:
    if not content:
        raise ValueError("Missing structured MCP result")
    if resource == "documents":
        return Part(
            plugin=plugin_name,
            status=content["status"],
            text=content["answer"],
            citations=content["citations"],
            evidence=content["sources"],
            summary=content["summary"],
        )
    return Part(
        plugin=plugin_name,
        status=content["status"],
        text=content["forecast"],
        attribution=content["attribution"],
    )


def _tool_definition(resource: BuiltinResource, plugin: Plugin) -> types.Tool:
    if plugin.effect != "read":
        raise ValueError("A built-in MCP resource requires a read-only workflow")
    return types.Tool(
        name=plugin.native_name or _TOOL_NAMES[resource],
        description=plugin.description,
        inputSchema=plugin.spec()["function"]["parameters"],
        outputSchema=diagram_schema() if plugin.diagram_basis else None,
        annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False),
    )


def create_builtin_server(
    resource: BuiltinResource,
    plugin: Plugin | tuple[Plugin, ...],
    context: TurnContext,
    *,
    include_host_context: bool = False,
) -> Server:
    """Bind one domain's enabled workflows to one authenticated connection."""
    server = Server(f"{resource}-server")
    plugins = (plugin,) if isinstance(plugin, Plugin) else plugin
    definitions = [(entry, _tool_definition(resource, entry)) for entry in plugins]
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
            logger.warning("MCP resource %s failed (%s)", resource, type(exc).__name__)
            raise RuntimeError("Workflow unavailable") from None

    return server


def builtin_session(
    resource: BuiltinResource, plugin: Plugin | tuple[Plugin, ...], context: TurnContext
) -> AbstractAsyncContextManager[ClientSession]:
    return create_connected_server_and_client_session(
        create_builtin_server(resource, plugin, context, include_host_context=True)
    )


def bind_builtin(
    resource: BuiltinResource,
    plugin: Plugin,
    *,
    name: str | None = None,
    siblings: tuple[Plugin, ...] = (),
) -> Plugin:
    public_name = plugin.name if name is None else name
    definition = _tool_definition(resource, plugin)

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
