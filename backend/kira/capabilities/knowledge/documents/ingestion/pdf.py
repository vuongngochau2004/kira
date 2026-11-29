"""Parse a PDF into a ``DocumentModel``.

Pages with a usable text layer are read with PyMuPDF (lines with font sizes, ruled tables). Pages without
text, or whose text layer is damaged, are rendered and sent to OCR. Repeated headers/footers and page
numbers are marked so chunking can skip them.
"""

import logging
import math
import re
import statistics
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import replace

import pymupdf

from kira.capabilities.knowledge.documents.ingestion.layout import (
    FontLevel,
    TextLine,
    blocks_from_lines,
)
from kira.capabilities.knowledge.documents.ingestion.model import (
    BBox,
    Block,
    BlockKind,
    DocumentModel,
    Page,
)
from kira.capabilities.knowledge.documents.ingestion.quality import needs_ocr
from kira.providers.ocr import OCRPage, PaddleOCR

logger = logging.getLogger(__name__)

OCR_ZOOM = 3.0  # render scale for OCR: 72 dpi * 3 = 216 dpi
_HEADING_SIZE_RATIO = 1.2  # a line this much larger than body text is a heading
_MAX_FONT_LEVELS = 3
_FURNITURE_MARGIN = 0.07  # top/bottom share of the page where headers and footers live
_SCAN_IMAGE_COVERAGE = 0.7  # an image covering this share of the page makes it a scan
_PAGE_NUMBER = re.compile(r"^(trang|page)?\s*[-–]?\s*\d+\s*((/|of|trên)\s*\d+)?\s*[-–]?$")


def _page_lines(page: pymupdf.Page) -> list[TextLine]:
    lines = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [span for span in line["spans"] if span["text"].strip()]
            if not spans:
                continue
            main = max(spans, key=lambda span: len(span["text"]))
            text = "".join(span["text"] for span in line["spans"])
            lines.append(TextLine(text=text, box=tuple(line["bbox"]), font_size=main["size"]))
    return lines


def _font_level(lines: list[TextLine]) -> FontLevel:
    """Map font sizes clearly above the body size to heading levels 1..3, largest first."""
    weighted = [round(line.font_size, 1) for line in lines for _ in line.text if line.font_size]
    if not weighted:
        return lambda size: None
    body = statistics.median(weighted)
    heading_sizes = sorted(
        {
            round(line.font_size, 1)
            for line in lines
            if line.font_size and line.font_size >= body * _HEADING_SIZE_RATIO
        },
        reverse=True,
    )
    levels = {size: min(rank + 1, _MAX_FONT_LEVELS) for rank, size in enumerate(heading_sizes)}
    return lambda size: levels.get(round(size, 1)) if size else None


def _inside(box: BBox, area: BBox) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return area[0] <= cx <= area[2] and area[1] <= cy <= area[3]


def _tables(page: pymupdf.Page) -> list[tuple[BBox, str]]:
    try:
        found = page.find_tables().tables
    except Exception:
        logger.warning("Table detection failed on page %d", page.number + 1, exc_info=True)
        return []
    tables = []
    for table in found:
        markdown = table.to_markdown().replace("<br>", " ").strip()
        if markdown:
            tables.append((tuple(table.bbox), markdown))
    return tables


def _renumbered(blocks: list[Block], page: int) -> list[Block]:
    return [replace(block, id=f"p{page}-b{index}") for index, block in enumerate(blocks)]


def _text_layer_blocks(
    page: pymupdf.Page, lines: list[TextLine], number: int, font_level: FontLevel
) -> list[Block]:
    tables = _tables(page)
    outside = [line for line in lines if not any(_inside(line.box, box) for box, _ in tables)]
    blocks = blocks_from_lines(outside, page=number, font_level=font_level)
    blocks += [
        Block(id="", page=number, kind=BlockKind.TABLE, text=markdown, bbox=box)
        for box, markdown in tables
    ]
    blocks.sort(key=lambda block: block.bbox[1] if block.bbox else 0.0)
    return _renumbered(blocks, number)


async def _ocr_blocks(
    page: pymupdf.Page, number: int, ocr: PaddleOCR
) -> tuple[list[Block], OCRPage]:
    image = page.get_pixmap(matrix=pymupdf.Matrix(OCR_ZOOM, OCR_ZOOM)).tobytes("png")
    result = await ocr.recognize(image)
    lines = [TextLine(text=line.text, box=line.box) for line in result.lines]
    blocks = blocks_from_lines(lines, page=number, scale=OCR_ZOOM)
    if not result.positioned:  # plain-text OCR: no highlight, no header/footer guess
        blocks = [replace(block, bbox=None) for block in blocks]
    return blocks, result


def _is_scan(page: pymupdf.Page) -> bool:
    """A page covered by one image is a scan, even if scanner software added a text layer."""
    page_area = page.rect.width * page.rect.height
    for image in page.get_image_info():
        x0, y0, x1, y1 = image["bbox"]
        if (x1 - x0) * (y1 - y0) >= page_area * _SCAN_IMAGE_COVERAGE:
            return True
    return False


async def _parse_page(
    page: pymupdf.Page,
    lines: list[TextLine],
    font_level: FontLevel,
    ocr: PaddleOCR,
    on_ocr: Callable[[], Awaitable[None]] | None = None,
) -> tuple[Page, list[Block]]:
    number = page.number + 1
    width, height = page.rect.width, page.rect.height
    if not _is_scan(page) and not needs_ocr(" ".join(line.text for line in lines)):
        blocks = _text_layer_blocks(page, lines, number, font_level)
        return Page(number=number, width=width, height=height), blocks
    if on_ocr is not None:
        await on_ocr()
    try:
        blocks, result = await _ocr_blocks(page, number, ocr)
    except Exception as exc:
        logger.warning("OCR failed on page %d: %s", number, exc)
        error = f"OCR failed: {exc}"[:300]
        fallback = _text_layer_blocks(page, lines, number, font_level) if lines else []
        return Page(number, width, height, ocr_used=True, error=error), fallback
    confidence = round(result.confidence, 3)
    return Page(number, width, height, ocr_used=True, ocr_confidence=confidence), blocks


def _furniture_key(block: Block) -> str:
    return re.sub(r"\d+", "#", block.text.lower()).strip()


def mark_page_furniture(blocks: list[Block], pages: list[Page]) -> list[Block]:
    """Mark page numbers, and text repeated in the top/bottom margin of most pages, as header/footer."""
    heights = {page.number: page.height for page in pages}

    def zone(block: Block) -> BlockKind | None:
        if block.bbox is None or block.page not in heights:
            return None
        height = heights[block.page]
        if block.bbox[3] <= height * _FURNITURE_MARGIN:
            return BlockKind.HEADER
        if block.bbox[1] >= height * (1 - _FURNITURE_MARGIN):
            return BlockKind.FOOTER
        return None

    seen = Counter(
        {(zone(block), _furniture_key(block), block.page) for block in blocks if zone(block)}
    )
    repeats = Counter((kind, key) for kind, key, _ in seen)
    min_pages = max(2, math.ceil(len(pages) / 2))

    marked = []
    for block in blocks:
        kind = zone(block)
        is_number = _PAGE_NUMBER.match(block.text.lower().strip()) is not None
        if kind and (is_number or repeats[(kind, _furniture_key(block))] >= min_pages):
            block = replace(block, kind=kind)
        marked.append(block)
    return marked


async def parse_pdf(
    path: str, ocr: PaddleOCR, *, on_ocr: Callable[[], Awaitable[None]] | None = None
) -> DocumentModel:
    """Parse every page of the PDF at ``path``."""
    pages: list[Page] = []
    blocks: list[Block] = []
    with pymupdf.open(path) as pdf:
        layers = [_page_lines(page) for page in pdf]
        font_level = _font_level([line for lines in layers for line in lines])
        for page, lines in zip(pdf, layers, strict=True):
            parsed_page, page_blocks = await _parse_page(page, lines, font_level, ocr, on_ocr)
            if parsed_page.ocr_used:
                on_ocr = None
            pages.append(parsed_page)
            blocks.extend(page_blocks)
    return DocumentModel(
        parser="pymupdf",
        paginated=True,
        pages=pages,
        blocks=mark_page_furniture(blocks, pages),
    )
