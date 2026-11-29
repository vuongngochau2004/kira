from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from kira.capabilities.knowledge.comparison.evidence import validate_result
from kira.capabilities.knowledge.comparison.repository import EvidenceLedger
from kira.capabilities.knowledge.comparison.tools import ComparisonTools
from kira.capabilities.knowledge.documents.ingestion.model import Block, BlockKind
from kira.capabilities.knowledge.documents.schemas import (
    DocumentNotFoundError,
    PageContent,
    PageNotAvailableError,
    PageUnreadableError,
)
from kira.capabilities.knowledge.search.schemas import SearchHit


@pytest.fixture
def scope(tmp_path):
    a, b, owner = uuid4(), uuid4(), uuid4()
    repo = AsyncMock()
    repo.get_document.return_value = SimpleNamespace(status="completed", file_type="pdf")
    search, pages = AsyncMock(), AsyncMock()

    @asynccontextmanager
    async def services():
        yield repo, search, pages

    tools = ComparisonTools(owner, a, b, EvidenceLedger(tmp_path / "run"), services)
    return tools, repo, search, pages, owner, a, b


async def test_scoped_tools_use_authenticated_pair_and_record_only_read_pages(scope):
    tools, repo, search, pages, owner, a, b = scope
    await tools.check_pair()
    assert repo.get_document.await_count == 2
    search.execute.return_value = [
        SearchHit("1", str(a), "a.pdf", 0, 0, "snippet", 0.7, True, 2, 2),
        SearchHit("2", str(b), "b.pdf", 0, 0, "out of scope", 0.8, True, 2, 2),
    ]
    found = await tools.search_documents("A", "leave")
    assert len(found["passages"]) == 1 and found["passages"][0]["text"] == "snippet"
    search.execute.assert_awaited_once_with("leave", owner, document_id=a, limit=4)
    pages.read.return_value = PageContent(
        2, "a.pdf", [Block("b", 2, BlockKind.PARAGRAPH, "Trưởng phòng")], False, None, None
    )
    result = await tools.read_document_page("A", 2)
    assert result["blocks"] == [{"source": 1, "kind": "paragraph", "text": "Trưởng phòng"}]
    pages.read.assert_awaited_once_with(a, owner, 2)
    repo.get_document.return_value = None
    with pytest.raises(DocumentNotFoundError):
        await tools.search_documents("A", "leave")
    search.execute.assert_awaited_once()


async def test_rejects_invalid_side_and_page_before_read(scope):
    tools, _, search, pages, *_ = scope
    with pytest.raises(ValueError):
        await tools.search_documents("outside", "x")
    with pytest.raises(ValueError):
        await tools.read_document_page("A", 0)
    pages.read.assert_not_called()
    search.execute.assert_not_called()


async def test_failed_search_spends_budget_but_does_not_establish_an_evidence_gap(scope, tmp_path):
    tools, _, search, *_ = scope
    answer = '{"findings":[{"kind":"insufficient","text":"missing","sources":[]}]}'
    search.execute.return_value = []
    await tools.search_documents("A", "leave")
    search.execute.side_effect = RuntimeError("retrieval unavailable")
    for _ in range(2):
        with pytest.raises(RuntimeError, match="retrieval unavailable"):
            await tools.search_documents("B", "leave")
    with pytest.raises(ValueError, match="successful search"):
        validate_result(answer, tmp_path / "run")

    search.execute.side_effect = None
    await tools.search_documents("B", "leave")
    assert validate_result(answer, tmp_path / "run")["citations"] == []
    with pytest.raises(ValueError, match="limit"):
        await tools.search_documents("B", "leave")


async def test_operative_heading_and_paragraph_are_separately_citable_on_a_mixed_page(scope):
    tools, _, _, pages, *_ = scope
    pages.read.return_value = PageContent(
        1,
        "a.pdf",
        [
            Block("r", 1, BlockKind.HEADER, "Quy chế"),
            Block("h", 1, BlockKind.HEADING, "Điều 1. Trưởng phòng duyệt nghỉ phép"),
            Block("p", 1, BlockKind.PARAGRAPH, "Trưởng phòng duyệt."),
            Block("f", 1, BlockKind.FOOTER, "Trang 1"),
        ],
        False,
        None,
        None,
    )
    result = await tools.read_document_page("A", 1)
    assert result["blocks"] == [
        {"kind": "header", "text": "Quy chế"},
        {"kind": "heading", "text": "Điều 1. Trưởng phòng duyệt nghỉ phép", "source": 1},
        {"kind": "paragraph", "text": "Trưởng phòng duyệt.", "source": 2},
        {"kind": "footer", "text": "Trang 1"},
    ]


async def test_gap_requires_inspecting_a_candidate_from_the_correct_side(scope, tmp_path):
    tools, _, search, pages, _, a, b = scope
    answer = '{"findings":[{"kind":"insufficient","text":"missing","sources":[]}]}'
    path = tmp_path / "run"
    search.execute.return_value = [SearchHit("1", str(b), "b.pdf", 0, 0, "B", 1, True, 2, 4)]
    await tools.search_documents("B", "leave")
    search.execute.return_value = [SearchHit("2", str(a), "a.pdf", 0, 0, "A", 1, True, 3, 3)]
    await tools.search_documents("A", "leave")
    pages.read.return_value = PageContent(
        3, "a.pdf", [Block("a", 3, BlockKind.PARAGRAPH, "Một quy định khác")], False, None, None
    )
    await tools.read_document_page("A", 3)
    pages.read.return_value = PageContent(
        1, "b.pdf", [Block("b", 1, BlockKind.HEADING, "Mục lục")], False, None, None
    )
    await tools.read_document_page("B", 1)
    with pytest.raises(ValueError, match="candidate page.*B"):
        validate_result(answer, path)

    for error in (OSError("offline"), PageNotAvailableError("stored model is unavailable")):
        pages.read.side_effect = error
        with pytest.raises(type(error)):
            await tools.read_document_page("B", 3)
        with pytest.raises(ValueError, match="candidate page.*B"):
            validate_result(answer, path)

    pages.read.side_effect = PageUnreadableError("no readable text")
    with pytest.raises(PageUnreadableError):
        await tools.read_document_page("B", 3)
    assert "không đọc được" in validate_result(answer, path)["answer"].lower()

    pages.read.side_effect = None
    pages.read.return_value = PageContent(
        4, "b.pdf", [Block("b", 4, BlockKind.HEADING, "Hiệu lực")], False, None, None
    )
    await tools.read_document_page("B", 4)
    assert "không đọc được" not in validate_result(answer, path)["answer"].lower()
