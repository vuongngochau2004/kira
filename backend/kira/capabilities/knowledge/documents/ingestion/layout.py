"""Turn the text lines of one page into reading-ordered layout blocks.

Used for both text-layer pages (lines carry a font size) and OCR pages (no font size).
"""

import re
import statistics
from collections.abc import Callable
from dataclasses import dataclass

from kira.capabilities.knowledge.documents.ingestion.headings import heading_level, structural_level
from kira.capabilities.knowledge.documents.ingestion.model import BBox, Block, BlockKind
from kira.capabilities.knowledge.text import normalize_text

FontLevel = Callable[[float | None], int | None]

_LIST_MARKER = re.compile(r"^([-+•–*]\s|[a-zđ]\)\s|\d+[.)]\s)")
_SAME_ROW_RATIO = 0.6  # centre-y distance, as a share of line height, that still counts as one row
_COLUMN_GAP_RATIO = 3.0  # horizontal gap, as a share of line height, that splits side-by-side text
_PARAGRAPH_GAP_RATIO = 0.8  # vertical gap, as a share of median row height, that starts a new block


@dataclass(frozen=True)
class TextLine:
    """One line of text; ``box`` is in source units (PDF points or image pixels)."""

    text: str
    box: BBox
    font_size: float | None = None


@dataclass
class _Row:
    text: str
    box: BBox
    font_size: float | None

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]


def _union(a: BBox, b: BBox) -> BBox:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _row_groups(lines: list[TextLine]) -> list[list[TextLine]]:
    """Group lines whose vertical centres align, then split far-apart fragments of a group."""
    groups: list[list[TextLine]] = []
    for line in sorted(lines, key=lambda item: (item.box[1] + item.box[3]) / 2):
        centre = (line.box[1] + line.box[3]) / 2
        height = max(line.box[3] - line.box[1], 1.0)
        if groups:
            last = groups[-1][-1]
            if abs(centre - (last.box[1] + last.box[3]) / 2) < height * _SAME_ROW_RATIO:
                groups[-1].append(line)
                continue
        groups.append([line])

    split: list[list[TextLine]] = []
    for group in groups:
        group.sort(key=lambda item: item.box[0])
        current = [group[0]]
        for line in group[1:]:
            height = max(line.box[3] - line.box[1], 1.0)
            if line.box[0] - current[-1].box[2] > height * _COLUMN_GAP_RATIO:
                split.append(current)
                current = [line]
            else:
                current.append(line)
        split.append(current)
    return split


def _rows(lines: list[TextLine]) -> list[_Row]:
    rows = []
    for group in _row_groups(lines):
        box = group[0].box
        for line in group[1:]:
            box = _union(box, line.box)
        sizes = [line.font_size for line in group if line.font_size]
        text = normalize_text(" ".join(line.text for line in group))
        if text:
            rows.append(_Row(text=text, box=box, font_size=max(sizes) if sizes else None))
    return rows


def _scaled(box: BBox, scale: float) -> BBox:
    return (box[0] / scale, box[1] / scale, box[2] / scale, box[3] / scale)


def blocks_from_lines(
    lines: list[TextLine],
    page: int,
    scale: float = 1.0,
    font_level: FontLevel | None = None,
) -> list[Block]:
    """Group lines into headings, list items and paragraphs; boxes are divided by ``scale``."""
    rows = _rows([line for line in lines if line.text.strip()])
    if not rows:
        return []
    gap_limit = statistics.median(row.height for row in rows) * _PARAGRAPH_GAP_RATIO

    drafts: list[tuple[BlockKind, int, str, BBox]] = []
    previous: _Row | None = None
    for row in rows:
        level = heading_level(row.text)
        if level is None and font_level is not None and len(row.text) <= 120:
            level = font_level(row.font_size)
        near = previous is not None and row.box[1] - previous.box[3] <= gap_limit
        last = drafts[-1] if drafts else None
        if level is not None:
            continues_title = structural_level(row.text) is None
            if (
                near
                and continues_title
                and last
                and last[0] is BlockKind.HEADING
                and last[1] == level
            ):
                drafts[-1] = (last[0], level, f"{last[2]} {row.text}", _union(last[3], row.box))
            else:
                drafts.append((BlockKind.HEADING, level, row.text, row.box))
        elif _LIST_MARKER.match(row.text):
            drafts.append((BlockKind.LIST_ITEM, 0, row.text, row.box))
        elif near and last and last[0] is not BlockKind.HEADING:
            drafts[-1] = (last[0], 0, f"{last[2]} {row.text}", _union(last[3], row.box))
        else:
            drafts.append((BlockKind.PARAGRAPH, 0, row.text, row.box))
        previous = row

    return [
        Block(
            id=f"p{page}-b{index}",
            page=page,
            kind=kind,
            text=text,
            level=level,
            bbox=_scaled(box, scale),
        )
        for index, (kind, level, text, box) in enumerate(drafts)
    ]
