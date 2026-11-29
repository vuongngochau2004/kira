from unittest.mock import AsyncMock

import pytest

from kira.capabilities.knowledge.documents.schemas import (
    DocumentNotFoundError,
    PageNotAvailableError,
)


async def test_stdio_errors_expose_only_public_messages():
    pytest.importorskip("mcp")
    from mcp.server.fastmcp.exceptions import ToolError

    from kira.capabilities.knowledge.comparison.mcp_server import create_server

    tools = AsyncMock()
    server = create_server(tools)
    tools.search_documents.side_effect = ValueError("private provider response")
    with pytest.raises(ToolError, match="search is unavailable") as error:
        await server.call_tool("search_documents", {"side": "A", "query": "test"})
    assert "private provider response" not in str(error.value)
    tools.read_document_page.side_effect = DocumentNotFoundError("private object key")
    with pytest.raises(ToolError, match="Selected PDF is unavailable"):
        await server.call_tool("read_document_page", {"side": "A", "page": 2})
    tools.read_document_page.side_effect = PageNotAvailableError("private object key")
    content = await server.call_tool("read_document_page", {"side": "A", "page": 2})
    assert "unavailable" in str(content) and "private object key" not in str(content)
