from pathlib import Path

import pymupdf
import pytest

from kira.capabilities.knowledge.documents.ingestion.model import Block, BlockKind, Page
from kira.capabilities.knowledge.documents.ingestion.pdf import mark_page_furniture, parse_pdf
from kira.providers.ocr import OCRLine, OCRPage

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
]
FONT = next((path for path in FONT_CANDIDATES if Path(path).exists()), None)
needs_font = pytest.mark.skipif(FONT is None, reason="no Vietnamese-capable TTF font installed")

BODY = [
    "Quy định này hướng dẫn việc quản lý tài liệu nội bộ của đơn vị.",
    "Mọi cán bộ, viên chức có trách nhiệm thực hiện đúng quy trình lưu trữ.",
    "Tài liệu được phân loại theo mức độ mật và thời hạn bảo quản.",
]


class FakeOCR:
    def __init__(self, page: OCRPage | None = None, error: Exception | None = None) -> None:
        self.page, self.error, self.calls = page, error, 0

    async def recognize(self, image_bytes: bytes, language: str | None = None) -> OCRPage:
        self.calls += 1
        assert image_bytes.startswith(b"\x89PNG")
        if self.error:
            raise self.error
        assert self.page is not None
        return self.page


def _write(page: pymupdf.Page, y: float, text: str, size: float = 11) -> None:
    page.insert_text((72, y), text, fontsize=size, fontname="vn", fontfile=FONT)


def _two_page_pdf(path: Path) -> None:
    doc = pymupdf.open()
    for number in (1, 2):
        page = doc.new_page(width=595, height=842)
        _write(page, 40, "Công ty Minh An - Tài liệu nội bộ", 9)
        _write(
            page,
            120,
            f"Phần {number} của hướng dẫn sử dụng" if number == 2 else "Giới thiệu chung",
            18,
        )
        for offset, line in enumerate(BODY):
            _write(page, 160 + offset * 15, line)
        _write(page, 815, f"Trang {number}", 9)
    doc.save(path)


@needs_font
async def test_text_layer_pages_keep_structure_and_drop_page_furniture(tmp_path: Path) -> None:
    pdf = tmp_path / "guide.pdf"
    _two_page_pdf(pdf)
    ocr = FakeOCR()

    model = await parse_pdf(str(pdf), ocr)

    assert model.paginated and model.page_count == 2 and model.ocr_page_count == 0
    assert ocr.calls == 0
    page_one = [b for b in model.blocks if b.page == 1]
    kinds = [(b.kind, b.text) for b in page_one]
    assert kinds[0] == (BlockKind.HEADER, "Công ty Minh An - Tài liệu nội bộ")
    assert kinds[1] == (BlockKind.HEADING, "Giới thiệu chung")
    assert kinds[2] == (BlockKind.PARAGRAPH, " ".join(BODY))
    assert kinds[-1] == (BlockKind.FOOTER, "Trang 1")
    assert page_one[1].level == 1
    assert page_one[1].bbox is not None and page_one[1].bbox[1] < page_one[2].bbox[1]
    assert len({b.id for b in model.blocks}) == len(model.blocks)


@needs_font
async def test_ruled_tables_become_markdown_table_blocks(tmp_path: Path) -> None:
    pdf = tmp_path / "table.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for offset, line in enumerate(BODY):
        _write(page, 80 + offset * 15, line)
    cells = [["Đơn vị", "Số lượng"], ["Phòng Tổ chức", "12"], ["Phòng Đào tạo", "8"]]
    top, row_h, col_w = 200, 24, 200
    for r, row in enumerate(cells):
        for c, value in enumerate(row):
            x0, y0 = 72 + c * col_w, top + r * row_h
            page.draw_rect(pymupdf.Rect(x0, y0, x0 + col_w, y0 + row_h), color=(0, 0, 0), width=1)
            _write(page, y0 + 16, value)
    doc.save(pdf)

    model = await parse_pdf(str(pdf), FakeOCR())

    tables = [b for b in model.blocks if b.kind is BlockKind.TABLE]
    assert len(tables) == 1
    assert "Phòng Tổ chức" in tables[0].text and "|" in tables[0].text
    assert "<br>" not in tables[0].text
    paragraphs = " ".join(b.text for b in model.blocks if b.kind is BlockKind.PARAGRAPH)
    assert "Phòng Tổ chức" not in paragraphs
    assert model.blocks.index(tables[0]) == len(model.blocks) - 1


async def test_pages_without_text_are_ocr_d_and_boxes_scaled_to_points(tmp_path: Path) -> None:
    pdf = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    doc.save(pdf)
    ocr = FakeOCR(
        OCRPage(
            lines=[
                OCRLine("QUYẾT ĐỊNH", (300, 300, 600, 360), 0.9),
                OCRLine("Về việc ban hành quy chế làm việc", (300, 420, 1200, 470), 0.8),
            ],
            confidence=0.85,
        )
    )

    model = await parse_pdf(str(pdf), ocr)

    assert ocr.calls == 1
    assert model.pages[0].ocr_used and model.pages[0].ocr_confidence == pytest.approx(0.85)
    assert [(b.kind, b.text) for b in model.blocks] == [
        (BlockKind.HEADING, "QUYẾT ĐỊNH"),
        (BlockKind.PARAGRAPH, "Về việc ban hành quy chế làm việc"),
    ]
    assert model.blocks[0].bbox == pytest.approx((100.0, 100.0, 200.0, 120.0))


async def test_plain_text_ocr_gives_blocks_without_boxes(tmp_path: Path) -> None:
    """Synthetic reading-order boxes must not become highlights or header/footer guesses."""
    pdf = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    doc.save(pdf)
    lines = [OCRLine("Công văn số 12", (0, 0, 0, 18)), OCRLine("Nội dung công văn", (0, 20, 0, 38))]

    model = await parse_pdf(str(pdf), FakeOCR(OCRPage(lines, 0.9, positioned=False)))

    assert [b.text for b in model.blocks] and all(b.bbox is None for b in model.blocks)
    assert all(b.kind is not BlockKind.HEADER for b in model.blocks)


async def test_ocr_failure_is_recorded_on_the_page(tmp_path: Path) -> None:
    pdf = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    doc.save(pdf)

    model = await parse_pdf(str(pdf), FakeOCR(error=RuntimeError("OCR down")))

    assert model.blocks == []
    assert model.pages[0].ocr_used and "OCR down" in (model.pages[0].error or "")


def test_page_numbers_in_margins_are_footers_even_on_a_single_page() -> None:
    pages = [Page(number=1, width=595, height=842)]
    blocks = [
        Block(
            id="p1-b0", page=1, kind=BlockKind.PARAGRAPH, text="Nội dung", bbox=(72, 300, 500, 320)
        ),
        Block(
            id="p1-b1", page=1, kind=BlockKind.PARAGRAPH, text="- 1 -", bbox=(280, 810, 320, 825)
        ),
    ]

    marked = mark_page_furniture(blocks, pages)

    assert [b.kind for b in marked] == [BlockKind.PARAGRAPH, BlockKind.FOOTER]


@needs_font
async def test_scanned_pages_with_a_hidden_text_layer_are_ocr_d(tmp_path: Path) -> None:
    """Scanner software embeds its own (often garbled) text layer under a full-page image."""
    pdf = tmp_path / "scan-with-layer.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    image = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 85), False)
    image.clear_with(255)
    page.insert_image(page.rect, pixmap=image)
    for offset, line in enumerate(BODY):
        _write(page, 160 + offset * 15, line)
    doc.save(pdf)
    ocr = FakeOCR(
        OCRPage(lines=[OCRLine("Nội dung đọc lại", (300, 600, 900, 660), 0.9)], confidence=0.9)
    )

    model = await parse_pdf(str(pdf), ocr)

    assert ocr.calls == 1
    assert [b.text for b in model.blocks] == ["Nội dung đọc lại"]
