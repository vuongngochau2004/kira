from kira.capabilities.knowledge.documents.ingestion.layout import TextLine, blocks_from_lines
from kira.capabilities.knowledge.documents.ingestion.model import BlockKind


def _line(
    text: str, x0: float, y0: float, x1: float, y1: float, font_size: float | None = None
) -> TextLine:
    return TextLine(text=text, box=(x0, y0, x1, y1), font_size=font_size)


def test_lines_are_grouped_into_reading_ordered_blocks_in_pdf_points() -> None:
    lines = [
        _line("thực hiện từ ngày ký.", 100, 330, 600, 360),
        _line("QUYẾT ĐỊNH", 300, 100, 500, 140),
        _line("Điều 1. Phạm vi điều chỉnh", 100, 200, 700, 230),
        _line("Quy chế này áp dụng cho", 100, 240, 480, 270),
        _line("toàn bộ viên chức.", 490, 242, 800, 272),
        _line("Quyết định có hiệu lực", 100, 290, 500, 320),
    ]

    blocks = blocks_from_lines(lines, page=3, scale=2.0)

    assert [(b.kind, b.level, b.text) for b in blocks] == [
        (BlockKind.HEADING, 1, "QUYẾT ĐỊNH"),
        (BlockKind.HEADING, 4, "Điều 1. Phạm vi điều chỉnh"),
        (
            BlockKind.PARAGRAPH,
            0,
            "Quy chế này áp dụng cho toàn bộ viên chức. "
            "Quyết định có hiệu lực thực hiện từ ngày ký.",
        ),
    ]
    assert [b.id for b in blocks] == ["p3-b0", "p3-b1", "p3-b2"]
    assert blocks[2].bbox == (50.0, 120.0, 400.0, 180.0)


def test_a_large_vertical_gap_starts_a_new_paragraph() -> None:
    lines = [
        _line("Đoạn thứ nhất kết thúc.", 100, 100, 500, 130),
        _line("Đoạn thứ hai bắt đầu.", 100, 260, 500, 290),
    ]

    blocks = blocks_from_lines(lines, page=1, scale=1.0)

    assert [b.text for b in blocks] == ["Đoạn thứ nhất kết thúc.", "Đoạn thứ hai bắt đầu."]


def test_list_markers_start_list_items() -> None:
    lines = [
        _line("Các đơn vị có trách nhiệm:", 100, 100, 500, 130),
        _line("- Phòng Tổ chức cán bộ;", 120, 135, 500, 165),
        _line("- Phòng Kế hoạch tài chính.", 120, 170, 500, 200),
    ]

    blocks = blocks_from_lines(lines, page=1, scale=1.0)

    assert [b.kind for b in blocks] == [
        BlockKind.PARAGRAPH,
        BlockKind.LIST_ITEM,
        BlockKind.LIST_ITEM,
    ]


def test_blank_lines_are_ignored() -> None:
    assert blocks_from_lines([_line("   ", 0, 0, 10, 10)], page=1) == []


def test_far_apart_fragments_on_one_row_stay_separate() -> None:
    lines = [
        _line("BỘ GIÁO DỤC VÀ ĐÀO TẠO", 50, 50, 250, 70),
        _line("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", 330, 50, 560, 70),
    ]

    blocks = blocks_from_lines(lines, page=1)

    assert [b.text for b in blocks] == [
        "BỘ GIÁO DỤC VÀ ĐÀO TẠO",
        "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM",
    ]


def test_font_level_marks_large_lines_as_headings() -> None:
    lines = [
        _line("Introduction", 50, 50, 200, 70, font_size=18),
        _line("Body text of the section.", 50, 80, 300, 92, font_size=11),
    ]

    def font_level(size: float | None) -> int | None:
        return 1 if size and size >= 16 else None

    blocks = blocks_from_lines(lines, page=1, font_level=font_level)

    assert [(b.kind, b.level) for b in blocks] == [
        (BlockKind.HEADING, 1),
        (BlockKind.PARAGRAPH, 0),
    ]


def test_wrapped_title_lines_merge_but_adjacent_articles_do_not() -> None:
    lines = [
        _line("QUY CHẾ LÀM VIỆC", 100, 100, 400, 130),
        _line("CỦA VĂN PHÒNG", 100, 135, 400, 165),
        _line("Điều 1. Phạm vi", 100, 200, 400, 230),
        _line("Điều 2. Đối tượng", 100, 235, 400, 265),
    ]

    blocks = blocks_from_lines(lines, page=1)

    assert [b.text for b in blocks] == [
        "QUY CHẾ LÀM VIỆC CỦA VĂN PHÒNG",
        "Điều 1. Phạm vi",
        "Điều 2. Đối tượng",
    ]
