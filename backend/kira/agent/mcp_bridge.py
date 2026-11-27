"""Advertise this turn's exact tool schemas to the pinned Harness stdio client."""

import asyncio
import json
import sys

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server


async def exchange(socket: str, request: dict) -> dict:
    reader, writer = await asyncio.open_unix_connection(socket, limit=512 * 1024)
    try:
        writer.write(json.dumps(request).encode() + b"\n")
        await writer.drain()
        return json.loads(await reader.readline())
    finally:
        writer.close()
        await writer.wait_closed()


async def main(socket: str) -> None:
    server = Server("kira")

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        result = await exchange(socket, {"operation": "list"})
        return [
            types.Tool(
                name=tool["name"], description=tool["description"], inputSchema=tool["parameters"]
            )
            for tool in result["tools"]
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> dict:
        return await exchange(socket, {"operation": "call", "name": name, "arguments": arguments})

    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
