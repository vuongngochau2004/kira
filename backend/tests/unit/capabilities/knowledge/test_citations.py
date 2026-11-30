from kira.capabilities.knowledge.citations import check_citations
from kira.capabilities.knowledge.search.schemas import SearchHit


def _hit(index: int) -> SearchHit:
    return SearchHit(
        id=f"p{index}",
        document_id="d1",
        filename="quy-che.pdf",
        chunk_index=index,
        section=index,
        text=f"Nội dung {index}",
        score=0.9,
        reranked=True,
        page_start=index,
        page_end=index,
        heading_path=[f"Điều {index}"],
        boxes=[{"page": index, "bbox": [1.0, 2.0, 3.0, 4.0]}],
    )


SOURCES = [_hit(1), _hit(2), _hit(3)]


def test_cited_sources_are_returned_with_their_number() -> None:
    text, citations = check_citations(
        "Thời hạn là 3 ngày [2]. Áp dụng toàn trường [1][2].", SOURCES
    )

    assert text == "Thời hạn là 3 ngày [2]. Áp dụng toàn trường [1][2]."
    assert [c["number"] for c in citations] == [1, 2]
    assert citations[1] == {
        "number": 2,
        "chunk_id": "p2",
        "document_id": "d1",
        "filename": "quy-che.pdf",
        "chunk_index": 2,
        "page_start": 2,
        "page_end": 2,
        "heading_path": ["Điều 2"],
        "text": "Nội dung 2",
        "score": 0.9,
        "boxes": [{"page": 2, "bbox": [1.0, 2.0, 3.0, 4.0]}],
        "document_number": "",
        "title": "",
        "provision": "",
        "status_name": "",
        "source_url": "",
    }


def test_markers_pointing_to_no_source_are_removed() -> None:
    text, citations = check_citations("Đúng [3]. Bịa [7]. Lẫn lộn [1, 9].", SOURCES)

    assert text == "Đúng [3]. Bịa. Lẫn lộn [1]."
    assert [c["number"] for c in citations] == [1, 3]


def test_comma_lists_are_split_into_separate_markers() -> None:
    text, citations = check_citations("Hai nguồn [1, 3].", SOURCES)

    assert text == "Hai nguồn [1][3]."
    assert [c["number"] for c in citations] == [1, 3]


def test_an_answer_without_markers_has_no_citations() -> None:
    assert check_citations("Không có thông tin.", SOURCES) == ("Không có thông tin.", [])
