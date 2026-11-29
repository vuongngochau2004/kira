from kira.capabilities.knowledge.documents.ingestion.chunk import chunk_document, estimate_tokens
from kira.capabilities.knowledge.documents.ingestion.model import (
    Block,
    BlockKind,
    DocumentModel,
    Page,
)


def _b(index: int, page: int, kind: BlockKind, text: str, level: int = 0) -> Block:
    return Block(
        id=f"p{page}-b{index}",
        page=page,
        kind=kind,
        text=text,
        level=level,
        bbox=(10.0, 10.0 * index, 100.0, 10.0 * index + 8),
    )


def _model(blocks: list[Block], paginated: bool = True) -> DocumentModel:
    pages = [Page(number=n, width=595, height=842) for n in (1, 2)] if paginated else []
    return DocumentModel(parser="test", paginated=paginated, pages=pages, blocks=blocks)


def test_chunks_follow_sections_and_carry_heading_path_pages_and_boxes() -> None:
    model = _model(
        [
            _b(0, 1, BlockKind.HEADER, "Công ty Minh An"),
            _b(1, 1, BlockKind.HEADING, "QUY CHẾ LÀM VIỆC", 1),
            _b(2, 1, BlockKind.HEADING, "Chương I", 2),
            _b(3, 1, BlockKind.HEADING, "Điều 1. Phạm vi", 4),
            _b(4, 1, BlockKind.PARAGRAPH, "Quy chế áp dụng cho toàn bộ nhân sự."),
            _b(5, 2, BlockKind.LIST_ITEM, "- Nhân viên chính thức;"),
            _b(6, 2, BlockKind.FOOTER, "Trang 2"),
            _b(7, 2, BlockKind.HEADING, "Điều 2. Đối tượng", 4),
            _b(8, 2, BlockKind.PARAGRAPH, "Người lao động ký hợp đồng."),
        ]
    )

    chunks = chunk_document(model, title="quy-che.pdf", max_tokens=200)

    assert [c.text for c in chunks] == [
        "Điều 1. Phạm vi\nQuy chế áp dụng cho toàn bộ nhân sự.\n\n- Nhân viên chính thức;",
        "Điều 2. Đối tượng\nNgười lao động ký hợp đồng.",
    ]
    first, second = chunks
    assert first.heading_path == ["QUY CHẾ LÀM VIỆC", "Chương I", "Điều 1. Phạm vi"]
    assert second.heading_path == ["QUY CHẾ LÀM VIỆC", "Chương I", "Điều 2. Đối tượng"]
    assert (first.page_start, first.page_end) == (1, 2)
    assert [box["page"] for box in first.boxes] == [1, 1, 2]  # heading, paragraph, list item
    assert first.section != second.section
    assert [c.index for c in chunks] == [0, 1]
    assert first.embedding_text == (
        "quy-che.pdf\nQUY CHẾ LÀM VIỆC > Chương I > Điều 1. Phạm vi\n\n" + first.text
    )
    assert "Trang 2" not in first.text and "Công ty" not in first.text


def test_a_section_is_split_on_block_boundaries_when_too_long() -> None:
    paragraph = "Nội dung " * 30
    model = _model([_b(i, 1, BlockKind.PARAGRAPH, paragraph.strip()) for i in range(3)])

    chunks = chunk_document(model, title="t", max_tokens=70)

    assert len(chunks) == 3
    assert all(c.token_count <= 70 for c in chunks)
    assert len({c.section for c in chunks}) == 1


def test_an_oversized_paragraph_is_split_by_sentences() -> None:
    sentences = [f"Câu số {i} mô tả một bước trong quy trình xử lý hồ sơ." for i in range(20)]
    model = _model([_b(0, 1, BlockKind.PARAGRAPH, " ".join(sentences))])

    chunks = chunk_document(model, title="t", max_tokens=40)

    assert len(chunks) > 1
    assert all(c.token_count <= 40 for c in chunks)
    assert " ".join(c.text for c in chunks) == " ".join(sentences)


def test_an_oversized_table_is_split_by_rows_and_repeats_its_header() -> None:
    rows = "\n".join(f"| Đơn vị {i} | {i} |" for i in range(30))
    table = "| Đơn vị | Số |\n| --- | --- |\n" + rows
    model = _model([_b(0, 1, BlockKind.TABLE, table)])

    chunks = chunk_document(model, title="t", max_tokens=60)

    assert len(chunks) > 1
    assert all(c.text.startswith("| Đơn vị | Số |\n| --- | --- |\n") for c in chunks)
    assert all(c.token_count <= 60 for c in chunks)


def test_unpaginated_documents_have_no_page_numbers() -> None:
    model = _model([_b(0, 1, BlockKind.PARAGRAPH, "Nội dung.")], paginated=False)

    [chunk] = chunk_document(model, title="t", max_tokens=100)

    assert (chunk.page_start, chunk.page_end) == (None, None)
    assert chunk.embedding_text == "t\n\nNội dung."


def test_estimate_tokens_counts_words_and_punctuation() -> None:
    assert estimate_tokens("Điều 1. Phạm vi, đối tượng") == 8
    assert estimate_tokens("") == 0


def test_only_the_first_chunk_of_a_section_repeats_the_heading() -> None:
    body = "Nội dung " * 30
    model = _model(
        [
            _b(0, 1, BlockKind.HEADING, "Điều 3. Hiệu lực", 4),
            _b(1, 1, BlockKind.PARAGRAPH, body.strip()),
            _b(2, 1, BlockKind.PARAGRAPH, body.strip()),
        ]
    )

    chunks = chunk_document(model, title="t", max_tokens=80)

    assert [c.text.startswith("Điều 3. Hiệu lực\n") for c in chunks] == [True, False]
    assert all(c.token_count <= 80 for c in chunks)


def test_the_distribution_list_and_signature_block_are_not_chunked() -> None:
    model = _model(
        [
            _b(0, 1, BlockKind.HEADING, "Điều 2. Hiệu lực", 4),
            _b(1, 1, BlockKind.PARAGRAPH, "Quyết định có hiệu lực kể từ ngày ký."),
            _b(2, 1, BlockKind.PARAGRAPH, "Nơi nhận: KT. GIÁM ĐỐC"),
            _b(3, 1, BlockKind.LIST_ITEM, "- Như Điều 2;"),
            _b(4, 1, BlockKind.PARAGRAPH, "PGS.TS. Lê Văn A"),
            _b(0, 2, BlockKind.HEADING, "QUY ĐỊNH", 1),
            _b(1, 2, BlockKind.PARAGRAPH, "Phụ lục kèm theo quyết định."),
        ]
    )

    chunks = chunk_document(model, title="t", max_tokens=200)

    assert [c.text for c in chunks] == [
        "Điều 2. Hiệu lực\nQuyết định có hiệu lực kể từ ngày ký.",
        "QUY ĐỊNH\nPhụ lục kèm theo quyết định.",
    ]
    assert all(box["page"] == 1 for box in chunks[0].boxes) and len(chunks[0].boxes) == 2


def test_without_pages_the_signature_block_ends_at_the_next_heading() -> None:
    """DOCX puts every block on page 1: skipping "the rest of the page" would drop the attachment."""
    model = _model(
        [
            _b(0, 1, BlockKind.PARAGRAPH, "Quyết định có hiệu lực kể từ ngày ký."),
            _b(1, 1, BlockKind.PARAGRAPH, "Nơi nhận:"),
            _b(2, 1, BlockKind.LIST_ITEM, "- Lưu: VT."),
            _b(3, 1, BlockKind.HEADING, "QUY ĐỊNH", 1),
            _b(4, 1, BlockKind.HEADING, "Điều 1. Phạm vi", 4),
            _b(5, 1, BlockKind.PARAGRAPH, "Áp dụng cho các đơn vị."),
        ],
        paginated=False,
    )

    texts = [c.text for c in chunk_document(model, title="t.docx", max_tokens=200)]

    assert texts == [
        "Quyết định có hiệu lực kể từ ngày ký.",
        "Điều 1. Phạm vi\nÁp dụng cho các đơn vị.",
    ]
