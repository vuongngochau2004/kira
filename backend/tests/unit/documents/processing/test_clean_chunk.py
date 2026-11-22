from kira.documents.processing.chunker import chunk_document
from kira.documents.processing.cleaner import clean_document


def test_clean_document_preserves_page_markers_when_stripping_html() -> None:
    text = "<!-- page 2 -->\n<p>Điều 1. Nội dung</p>"

    cleaned = clean_document(text)

    assert "<!-- page 2 -->" in cleaned
    assert "<p>" not in cleaned
    assert "Điều 1. Nội dung" in cleaned


def test_chunk_document_splits_long_text_into_bounded_chunks() -> None:
    paragraphs = [f"Đoạn {i}. " + "Nội dung quy trình nội bộ. " * 40 for i in range(6)]

    chunks = chunk_document("\n\n".join(paragraphs), document_id="doc-1", chunk_size=200)

    assert len(chunks) > 1
    assert all(chunk.token_count <= 200 for chunk in chunks)
    assert [chunk.index for chunk in chunks] == list(range(len(chunks)))


def test_chunk_document_returns_nothing_for_blank_text() -> None:
    assert chunk_document("   \n\n  ") == []
