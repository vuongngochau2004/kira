import json
from uuid import uuid4

import pytest

from kira.capabilities.knowledge.comparison.evidence import validate_result
from kira.capabilities.knowledge.comparison.repository import EvidenceLedger
from kira.capabilities.knowledge.documents.ingestion.model import Block, BlockKind


def add(ledger, side, doc, page, text):
    block = Block(id="p1", page=page, kind=BlockKind.PARAGRAPH, text=text, bbox=(1, 2, 3, 4))
    return ledger.record(side, doc, f"{side}.pdf", block)


def final(kind, text, sources):
    return json.dumps({"findings": [{"kind": kind, "text": text, "sources": sources}]})


def search_both(ledger):
    for side in ("A", "B"):
        ledger.reserve("search", side)
        ledger.complete_search(side, [])


def test_a_gap_requires_successful_searches_in_both_selected_documents(tmp_path):
    path = tmp_path / "evidence"
    ledger = EvidenceLedger(path)
    for side in ("A", "B"):
        ledger.reserve("search", side)
    with pytest.raises(ValueError, match="successful search"):
        validate_result(final("insufficient", "No sources", []), path)
    ledger.complete_search("A", [])
    with pytest.raises(ValueError, match="successful search"):
        validate_result(final("insufficient", "No sources", []), path)
    ledger.complete_search("B", [])
    assert "A và B" in validate_result(final("insufficient", "No sources", []), path)["answer"]


def test_both_sides_required_per_claim_and_citations_open_exact_pages(tmp_path):
    path = tmp_path / "evidence"
    ledger = EvidenceLedger(path)
    search_both(ledger)
    doc_a, doc_b = uuid4(), uuid4()
    a = add(ledger, "A", doc_a, 2, "Trưởng phòng")
    assert add(ledger, "A", doc_a, 2, "Trưởng phòng") == a
    b = add(ledger, "B", doc_b, 5, "Giám đốc")
    for bad in [[a], [b, 999], [a, True]]:
        with pytest.raises(ValueError):
            validate_result(final("changed", "new", bad), path)
    result = validate_result(final("changed", "Cấp duyệt đã thay đổi.", [a, b]), path)
    assert result["answer"].endswith(f"[{a}][{b}]")
    assert [
        (c["document_id"], c["page_start"], c["boxes"][0]["page"]) for c in result["citations"]
    ] == [(str(doc_a), 2, 2), (str(doc_b), 5, 5)]
    assert [c["chunk_id"] for c in result["citations"]] == [f"{doc_a}:2:p1", f"{doc_b}:5:p1"]


def test_one_sided_finding_has_fixed_gap_and_no_model_supplied_removal(tmp_path):
    path = tmp_path / "evidence"
    ledger = EvidenceLedger(path)
    search_both(ledger)
    a = add(ledger, "A", uuid4(), 3, "Quy định cũ")
    result = validate_result(final("insufficient", "Bản B đã bãi bỏ.", [a]), path)
    assert "bãi bỏ" not in result["answer"]
    assert "Quy định cũ" in result["answer"] and "B" in result["answer"]
    assert "bãi bỏ" not in str(result["findings"])


def test_pdf_footnotes_remain_visible_and_distinct_from_kira_citations(tmp_path):
    path = tmp_path / "evidence"
    ledger = EvidenceLedger(path)
    search_both(ledger)
    original = "Áp dụng [1] theo phụ lục[2, 3]."
    source = add(ledger, "A", uuid4(), 2, original)
    result = validate_result(final("insufficient", "Thiếu bằng chứng", [source]), path)

    assert (
        result["answer"].splitlines()[0] == f"Bản A: Áp dụng ［1］ theo phụ lục［2, 3］. [{source}]"
    )
    assert result["findings"][0]["text"] == result["answer"]
    assert result["citations"][0]["text"] == original


def test_budget_is_shared_across_parallel_calls_and_server_restarts(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    path = tmp_path / "evidence"
    ledger = EvidenceLedger(path)
    ledger.reserve("search", "A")
    ledger.reserve("search", "B")

    def attempt(i):
        try:
            EvidenceLedger(path).reserve("search", "A" if i % 2 else "B")
        except ValueError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(attempt, range(6))) == 2


def test_new_side_retains_its_first_search_and_page_reads_are_bounded(tmp_path):
    ledger = EvidenceLedger(tmp_path / "evidence")
    for _ in range(3):
        ledger.reserve("search", "A")
    with pytest.raises(ValueError):
        ledger.reserve("search", "A")
    ledger.reserve("search", "B")
    for _ in range(ledger.max_page_reads):
        ledger.reserve("read", "A")
    with pytest.raises(ValueError):
        ledger.reserve("read", "B")
