"""Run KIRA's dedicated comparison tool server over MCP stdio."""

import asyncio
import logging
import os
from pathlib import Path
from uuid import UUID

from mcp.server.fastmcp import FastMCP

from kira.comparison.dependencies import comparison_services
from kira.comparison.repository import EvidenceLedger
from kira.comparison.schemas import ComparisonInputError, Side
from kira.comparison.tools import ComparisonTools
from kira.db.session import close_db
from kira.documents.schemas import DocumentNotFoundError, PageNotAvailableError, PageUnreadableError

logger = logging.getLogger(__name__)


def create_server(tools: ComparisonTools) -> FastMCP:
    server = FastMCP("kira")

    @server.tool(description=ComparisonTools.search_documents.__doc__)
    async def search_documents(side: Side, query: str) -> dict:
        try:
            return await tools.search_documents(side, query)
        except DocumentNotFoundError:
            raise ValueError("Selected PDF is unavailable") from None
        except ComparisonInputError:
            raise
        except Exception:
            logger.exception("Comparison search failed")
            raise RuntimeError("Document search is unavailable") from None

    @server.tool(description=ComparisonTools.read_document_page.__doc__)
    async def read_document_page(side: Side, page: int) -> dict:
        try:
            return await tools.read_document_page(side, page)
        except PageUnreadableError:
            return {"side": side, "page": page, "unavailable": True, "reason": "no_readable_text"}
        except PageNotAvailableError:
            return {"side": side, "page": page, "unavailable": True}
        except DocumentNotFoundError:
            raise ValueError("Selected PDF is unavailable") from None
        except ComparisonInputError:
            raise
        except Exception:
            logger.exception("Comparison page lookup failed")
            raise RuntimeError("Page read is unavailable") from None

    return server


async def main() -> None:
    tools = ComparisonTools(
        UUID(os.environ["KIRA_COMPARE_USER"]),
        UUID(os.environ["KIRA_COMPARE_A"]),
        UUID(os.environ["KIRA_COMPARE_B"]),
        EvidenceLedger(Path(os.environ["KIRA_COMPARE_LEDGER"])),
        comparison_services,
    )
    try:
        await tools.check_pair()
        await create_server(tools).run_stdio_async()
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
