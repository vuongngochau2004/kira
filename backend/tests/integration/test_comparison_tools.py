"""Opt-in wire contract over the two synthetic evaluation PDFs."""

import json
import os
import sys
from pathlib import Path
from uuid import UUID

import pytest

from kira.capabilities.knowledge.comparison.evidence import validate_result
from kira.db.session import async_session_factory
from kira.deps import document_pages_service, document_repository
from kira.evaluation.knowledge.comparison import EDITION_A, EDITION_B

pytestmark = pytest.mark.integration


async def test_selected_pair_over_stdio(tmp_path):
    if os.getenv("RUN_COMPARISON_INTEGRATION") != "1":
        pytest.skip("Enable explicitly for the synthetic comparison account")
    mcp = pytest.importorskip("mcp")
    from mcp.client.stdio import stdio_client

    owner = UUID(os.environ["KIRA_COMPARE_USER"])
    pair = {s: UUID(os.environ[f"KIRA_COMPARE_{s}"]) for s in ("A", "B")}
    ledger = tmp_path / "evidence.sqlite"
    backend = Path(__file__).resolve().parents[2]
    params = mcp.StdioServerParameters(
        command=sys.executable,
        args=["-m", "kira.capabilities.knowledge.comparison.mcp_server"],
        cwd=str(backend),
        env={**os.environ, "KIRA_COMPARE_LEDGER": str(ledger)},
    )
    refs = []
    async with async_session_factory() as db:
        for side, filename in [("A", EDITION_A), ("B", EDITION_B)]:
            doc = await document_repository(db).get_document(pair[side], owner)
            assert doc is not None and doc.filename == filename and doc.status == "completed"
        async with stdio_client(params) as streams, mcp.ClientSession(*streams) as client:
            await client.initialize()
            assert {t.name for t in (await client.list_tools()).tools} == {
                "search_documents",
                "read_document_page",
            }
            for side, page, excerpt in [
                ("A", 2, "Trưởng phòng trực tiếp"),
                ("B", 3, "Giám đốc nhân sự"),
            ]:
                found = await client.call_tool(
                    "search_documents", {"side": side, "query": "ai phê duyệt đơn nghỉ phép năm"}
                )
                assert not found.isError
                passages = json.loads(found.content[0].text)["passages"]
                assert any(hit["page_start"] <= page <= hit["page_end"] for hit in passages)
                read = await client.call_tool("read_document_page", {"side": side, "page": page})
                assert not read.isError
                blocks = json.loads(read.content[0].text)["blocks"]
                refs.append(next(block["source"] for block in blocks if excerpt in block["text"]))
                image = await document_pages_service(db).render(pair[side], owner, page, zoom=1)
                assert image.startswith(b"\x89PNG")
    answer = {"findings": [{"kind": "changed", "text": "Cấp duyệt thay đổi.", "sources": refs}]}
    result = validate_result(json.dumps(answer), ledger)
    assert [(c["document_id"], c["page_start"]) for c in result["citations"]] == [
        (str(pair["A"]), 2),
        (str(pair["B"]), 3),
    ]
    assert all(c["boxes"] for c in result["citations"])
