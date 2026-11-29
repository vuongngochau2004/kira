import pytest

from kira.capabilities.knowledge.documents.ingestion.legal import (
    DUPLICATE_PROVISION_WARNING,
    UNBALANCED_QUOTES_WARNING,
    LegalParseError,
    ProvisionLevel,
    legal_chunks,
    parse_legal_structure,
)
from kira.capabilities.knowledge.documents.ingestion.model import Block, BlockKind, DocumentModel

SAMPLE_LAW = """<!-- page 1 -->
QUỐC HỘI
Luật số: 31/2024/QH15

LUẬT ĐẤT ĐAI

Căn cứ Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam;
Căn cứ Luật Ban hành văn bản quy phạm pháp luật số 80/2015/QH13;

Chương I
QUY ĐỊNH CHUNG

Điều 1. Phạm vi điều chỉnh
Luật này quy định về chế độ sở hữu đất đai.

Điều 2. Giải thích từ ngữ
Trong Luật này, các từ ngữ dưới đây được hiểu như sau:
1. Bản đồ địa chính là bản đồ thể hiện các thửa đất.
2. Chủ sử dụng đất bao gồm:
a) Cá nhân trong nước;
b) Tổ chức kinh tế.
<!-- page 2 -->
Chương II
QUYỀN CỦA NHÀ NƯỚC

**Điều 3. Quyền của Nhà nước**
1. Quyết định quy hoạch sử dụng đất.
Điều 3 được áp dụng thống nhất.

Phụ lục I
Điều 1. Mẫu đơn không phải điều khoản
"""

AMENDING_LAW = """Luật số: 99/2026/QH15
Căn cứ Hiến pháp;
Điều 1. Sửa đổi, bổ sung một số điều của Luật Đất đai số 31/2024/QH15
1. Sửa đổi, bổ sung khoản 1 Điều 3 như sau:
“1. Quyết định quy hoạch và kế hoạch sử dụng đất.”
2. Bổ sung Điều 3a vào sau Điều 3 như sau:
“Điều 3a. Quyền định giá đất
1. Nhà nước quyết định giá đất.”
Điều 2. Hiệu lực thi hành
Luật này có hiệu lực thi hành từ ngày 01 tháng 7 năm 2026.
"""


def _by_key(text: str):
    return {p.key: p for p in parse_legal_structure(text).provisions}


def test_parses_article_clause_point_tree() -> None:
    provisions = _by_key(SAMPLE_LAW)
    assert list(provisions) == [
        "D1",
        "D2",
        "D2.K1",
        "D2.K2",
        "D2.K2.a",
        "D2.K2.b",
        "D3",
        "D3.K1",
    ]
    assert provisions["D2.K2.a"].level is ProvisionLevel.POINT
    assert provisions["D2.K2.a"].parent == "D2.K2"
    assert provisions["D2.K2"].parent == "D2"
    assert provisions["D2"].parent is None


def test_article_text_is_own_text_only() -> None:
    article = _by_key(SAMPLE_LAW)["D2"]
    assert article.label == "Điều 2"
    assert article.heading == "Giải thích từ ngữ"
    assert article.text == (
        "Điều 2. Giải thích từ ngữ\nTrong Luật này, các từ ngữ dưới đây được hiểu như sau:"
    )


def test_bold_heading_and_body_line_starting_with_dieu() -> None:
    provisions = _by_key(SAMPLE_LAW)
    assert provisions["D3"].heading == "Quyền của Nhà nước"
    assert provisions["D3.K1"].text == (
        "1. Quyết định quy hoạch sử dụng đất.\nĐiều 3 được áp dụng thống nhất."
    )


def test_pages_and_chapters() -> None:
    provisions = _by_key(SAMPLE_LAW)
    assert provisions["D1"].page == 1
    assert provisions["D3"].page == 2
    assert provisions["D1"].chapter == "Chương I. QUY ĐỊNH CHUNG"
    assert provisions["D3"].chapter == "Chương II. QUYỀN CỦA NHÀ NƯỚC"


def test_preamble_keeps_can_cu_lines_and_appendix_is_ignored() -> None:
    result = parse_legal_structure(SAMPLE_LAW)
    assert "Căn cứ Luật Ban hành văn bản quy phạm pháp luật số 80/2015/QH13;" in result.preamble
    assert "Mẫu đơn" not in "".join(p.text for p in result.provisions)
    assert result.warnings == ()


def test_quoted_amendment_content_stays_inside_clause() -> None:
    provisions = _by_key(AMENDING_LAW)
    assert list(provisions) == [
        "D1",
        "D1.K1",
        "D1.K2",
        "D2",
    ]
    clause_two = provisions["D1.K2"].text
    assert "“Điều 3a. Quyền định giá đất" in clause_two
    assert "1. Nhà nước quyết định giá đất.”" in clause_two


def test_unbalanced_quote_does_not_swallow_following_articles() -> None:
    broken = AMENDING_LAW.replace(
        "1. Nhà nước quyết định giá đất.”", "1. Nhà nước quyết định giá đất."
    )
    result = parse_legal_structure(broken)
    keys = [p.key for p in result.provisions]
    assert "D2" in keys
    assert result.warnings == (UNBALANCED_QUOTES_WARNING,)


def test_document_without_articles_raises() -> None:
    with pytest.raises(LegalParseError):
        parse_legal_structure("Chỉ là một đoạn văn bản thông thường.")


BROKEN_SECOND_QUOTE = """Luật số: 50/2026/QH15
Điều 1. Sửa đổi, bổ sung một số điều của Luật Đất đai số 31/2024/QH15
1. Sửa đổi, bổ sung Điều 4 như sau:
“Điều 4. Giải thích từ ngữ
1. Định nghĩa A.
2. Định nghĩa B.”
2. Sửa đổi khoản 1 Điều 9 như sau:
“1. Nội dung mới chưa đóng ngoặc
Điều 2. Hiệu lực thi hành
Luật này có hiệu lực từ ngày 01 tháng 7 năm 2026.
"""


def test_broken_quote_recovers_at_next_outer_article_without_damaging_earlier_quotes() -> None:
    result = parse_legal_structure(BROKEN_SECOND_QUOTE)
    provisions = {p.key: p for p in result.provisions}
    assert list(provisions) == [
        "D1",
        "D1.K1",
        "D1.K2",
        "D2",
    ]
    assert "2. Định nghĩa B.”" in provisions["D1.K1"].text
    assert provisions["D1.K2"].text.startswith("2. Sửa đổi khoản 1 Điều 9")
    assert provisions["D2"].text.startswith("Điều 2. Hiệu lực thi hành")
    assert result.warnings == (UNBALANCED_QUOTES_WARNING,)


def test_duplicate_provision_key_is_kept_as_text_with_warning() -> None:
    result = parse_legal_structure("Điều 1. Tên\n1. Thứ nhất.\n1. Lặp lại.")
    provisions = {p.key: p for p in result.provisions}
    assert provisions["D1.K1"].text == "1. Thứ nhất.\n1. Lặp lại."
    assert result.warnings == (DUPLICATE_PROVISION_WARNING,)


def _model(text: str, paginated: bool = False) -> DocumentModel:
    blocks = [
        Block(id=f"b{i}", page=1, kind=BlockKind.PARAGRAPH, text=line)
        for i, line in enumerate(text.splitlines())
        if line.strip()
    ]
    return DocumentModel(parser="test", paginated=paginated, blocks=blocks)


def test_short_articles_are_one_chunk_and_long_ones_split_by_clause() -> None:
    long_clause = " ".join(["từ"] * 60)
    text = f"Điều 1. Ngắn\nMột câu.\nĐiều 2. Dài\nMở đầu điều.\n1. {long_clause}\n2. {long_clause}"

    chunks, warnings = legal_chunks(_model(text), "45/2019/QH14 Bộ luật Lao động", max_tokens=80)

    assert [chunk.provision for chunk in chunks] == ["D1", "D2", "D2.K1", "D2.K2"]
    assert chunks[0].text == "Điều 1. Ngắn\nMột câu."
    assert chunks[2].text.startswith("Điều 2. Dài\n1. từ")
    assert chunks[2].heading_path == ["Điều 2. Dài", "Khoản 1"]
    assert chunks[0].embedding_text.startswith("45/2019/QH14 Bộ luật Lao động\nĐiều 1. Ngắn")
    assert warnings == []


def test_a_document_without_articles_cannot_be_chunked_as_law() -> None:
    with pytest.raises(LegalParseError):
        legal_chunks(_model("Thông báo lịch họp."), "x", max_tokens=400)


def test_a_section_heading_joins_the_path_instead_of_the_previous_article() -> None:
    text = (
        "Chương VII\nTHỜI GIỜ LÀM VIỆC\nMục 1. THỜI GIỜ LÀM VIỆC\nĐiều 105. Thời giờ\n1. Tám giờ.\n"
        "Mục 2. THỜI GIỜ NGHỈ NGƠI\nĐiều 109. Nghỉ giữa giờ\n1. Ba mươi phút."
    )

    chunks, _ = legal_chunks(_model(text), "x", max_tokens=400)

    assert [chunk.heading_path for chunk in chunks] == [
        ["Chương VII. THỜI GIỜ LÀM VIỆC", "Mục 1. THỜI GIỜ LÀM VIỆC", "Điều 105. Thời giờ"],
        ["Chương VII. THỜI GIỜ LÀM VIỆC", "Mục 2. THỜI GIỜ NGHỈ NGƠI", "Điều 109. Nghỉ giữa giờ"],
    ]
    assert "Mục 2" not in chunks[0].text
