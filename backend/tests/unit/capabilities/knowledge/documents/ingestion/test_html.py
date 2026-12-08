from pathlib import Path

from kira.capabilities.knowledge.documents.ingestion.html import parse_html, parse_html_text
from kira.capabilities.knowledge.documents.ingestion.legal import legal_chunks
from kira.capabilities.knowledge.documents.ingestion.model import BlockKind

FIXTURE = Path(__file__).parents[5] / "fixtures" / "bo-luat-lao-dong-excerpt.html"


def test_paragraphs_line_breaks_and_tables_become_blocks() -> None:
    model = parse_html_text(
        "<html><head><title>x</title><style>p{}</style></head><body>"
        "<table><tr><td><p>QUỐC HỘI<br>---</p></td><td>Số: 1</td></tr></table>"
        "<p>Điều 1.&nbsp;Phạm vi</p><p>  </p><ul><li>a) mục một</li></ul></body></html>"
    )

    assert not model.paginated
    assert [(block.kind, block.text) for block in model.blocks] == [
        (BlockKind.TABLE, "| QUỐC HỘI --- | Số: 1 |\n| --- | --- |"),
        (BlockKind.HEADING, "Điều 1. Phạm vi"),
        (BlockKind.LIST_ITEM, "a) mục một"),
    ]


def test_the_labour_code_text_from_vbpl_splits_into_articles_and_clauses() -> None:
    model = parse_html(str(FIXTURE))

    chunks, warnings = legal_chunks(model, "45/2019/QH14 Bộ luật Lao động", max_tokens=400)

    by_provision = {chunk.provision: chunk for chunk in chunks}
    assert list(by_provision)[:3] == ["D1", "D2", "D3"]
    assert by_provision["D1"].heading_path == [
        "Chương I. NHỮNG QUY ĐỊNH CHUNG",
        "Điều 1. Phạm vi điều chỉnh",
    ]
    assert "Người sử dụng lao động là doanh nghiệp" in by_provision["D3.K2"].text
    assert by_provision["D3.K2"].text.startswith("Điều 3. Giải thích từ ngữ\n2.")
    assert warnings == []
