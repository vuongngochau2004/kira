import pytest

from kira.capabilities.knowledge.documents.ingestion.headings import heading_level
from kira.capabilities.knowledge.text import normalize_text


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("PHẦN I. QUY ĐỊNH CHUNG", 1),
        ("Phụ lục 02", 1),
        ("QUYẾT ĐỊNH", 1),
        ("Chương II", 2),
        ("CHƯƠNG III. TỔ CHỨC THỰC HIỆN", 2),
        ("I. MỤC ĐÍCH, YÊU CẦU", 2),
        ("Mục 1. Phạm vi", 3),
        ("Điều 5. Trách nhiệm thi hành", 4),
        ("Điều 12a: Sửa đổi", 4),
    ],
)
def test_structural_and_caps_headings_get_their_level(text: str, level: int) -> None:
    assert heading_level(text) == level


@pytest.mark.parametrize(
    "text",
    [
        "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM",
        "Độc lập - Tự do - Hạnh phúc",
        "Điều này áp dụng cho mọi cán bộ, viên chức.",
        "Căn cứ Luật Tổ chức chính quyền địa phương ngày 19 tháng 6 năm 2015;",
        "I. Mục đích của kế hoạch là bảo đảm tiến độ và chất lượng công việc được giao trong năm.",
        "TP",
        "",
        "KT. GIÁM ĐỐC",
        "TM. ỦY BAN NHÂN DÂN",
        "PHÓ HIỆU TRƯỞNG",
    ],
)
def test_body_text_and_boilerplate_are_not_headings(text: str) -> None:
    assert heading_level(text) is None


def test_normalize_text_composes_unicode_and_collapses_whitespace() -> None:
    decomposed = "Học   viên\n\t lớp"

    assert normalize_text(decomposed) == "Học viên lớp"
