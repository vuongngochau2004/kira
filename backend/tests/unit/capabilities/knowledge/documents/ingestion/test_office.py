from pathlib import Path

import docx

from kira.capabilities.knowledge.documents.ingestion.model import BlockKind
from kira.capabilities.knowledge.documents.ingestion.office import parse_docx, parse_text


def test_docx_keeps_heading_styles_lists_and_tables_in_body_order(tmp_path: Path) -> None:
    path = tmp_path / "quy-trinh.docx"
    document = docx.Document()
    document.add_heading("Quy trình tiếp nhận hồ sơ", level=1)
    document.add_paragraph("Bộ phận một cửa tiếp nhận hồ sơ trong giờ hành chính.")
    document.add_paragraph("Kiểm tra thành phần hồ sơ", style="List Bullet")
    document.add_heading("Thời hạn giải quyết", level=2)
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Thủ tục", "Số ngày"
    table.cell(1, 0).text, table.cell(1, 1).text = "Cấp bản sao", "3"
    document.add_paragraph("Điều 3. Hiệu lực thi hành")
    document.save(path)

    model = parse_docx(str(path))

    assert not model.paginated and model.parser == "docx"
    assert [(b.kind, b.level) for b in model.blocks] == [
        (BlockKind.HEADING, 1),
        (BlockKind.PARAGRAPH, 0),
        (BlockKind.LIST_ITEM, 0),
        (BlockKind.HEADING, 2),
        (BlockKind.TABLE, 0),
        (BlockKind.HEADING, 4),
    ]
    assert model.blocks[4].text == "| Thủ tục | Số ngày |\n| --- | --- |\n| Cấp bản sao | 3 |"
    assert all(b.page == 1 and b.bbox is None for b in model.blocks)


def test_markdown_headings_lists_and_wrapped_paragraphs(tmp_path: Path) -> None:
    path = tmp_path / "ghi-chu.md"
    path.write_text(
        "# Hướng dẫn\n\nĐoạn văn được\nngắt dòng giữa chừng.\n\n## Lưu ý\n\n- Mục một\n- Mục hai\n",
        encoding="utf-8",
    )

    model = parse_text(str(path), markdown=True)

    assert [(b.kind, b.level, b.text) for b in model.blocks] == [
        (BlockKind.HEADING, 1, "Hướng dẫn"),
        (BlockKind.PARAGRAPH, 0, "Đoạn văn được ngắt dòng giữa chừng."),
        (BlockKind.HEADING, 2, "Lưu ý"),
        (BlockKind.LIST_ITEM, 0, "- Mục một"),
        (BlockKind.LIST_ITEM, 0, "- Mục hai"),
    ]


def test_plain_text_uses_heading_heuristics(tmp_path: Path) -> None:
    path = tmp_path / "van-ban.txt"
    path.write_text("QUYẾT ĐỊNH\n\nĐiều 1. Phạm vi\n\nNội dung điều một.", encoding="utf-8")

    model = parse_text(str(path), markdown=False)

    assert [(b.kind, b.level) for b in model.blocks] == [
        (BlockKind.HEADING, 1),
        (BlockKind.HEADING, 4),
        (BlockKind.PARAGRAPH, 0),
    ]
