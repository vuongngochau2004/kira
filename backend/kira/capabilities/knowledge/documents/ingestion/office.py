"""Parse DOCX and plain-text/Markdown files into a ``DocumentModel`` (no pages, no boxes)."""

import re
from pathlib import Path

import docx
from docx.document import Document as DocxDocument
from docx.table import Table
from docx.text.paragraph import Paragraph

from kira.capabilities.knowledge.documents.ingestion.headings import heading_level
from kira.capabilities.knowledge.documents.ingestion.model import Block, BlockKind, DocumentModel
from kira.capabilities.knowledge.text import normalize_text

_LIST_MARKER = re.compile(r"^([-+•–*]\s|[a-zđ]\)\s|\d+[.)]\s)")
_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+)$")
_DOCX_HEADING_STYLE = re.compile(r"^heading\s+(\d)$", re.IGNORECASE)


def _block(index: int, kind: BlockKind, text: str, level: int = 0) -> Block:
    return Block(id=f"p1-b{index}", page=1, kind=kind, text=text, level=level)


def table_to_markdown(rows: list[list[str]]) -> str:
    """Render rows as a Markdown table; the first row is the header."""
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    cells = [[cell.replace("|", "\\|") for cell in row] + [""] * (width - len(row)) for row in rows]
    lines = ["| " + " | ".join(cells[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
    lines += ["| " + " | ".join(row) + " |" for row in cells[1:]]
    return "\n".join(lines)


def _paragraph_kind(paragraph: Paragraph, text: str) -> tuple[BlockKind, int]:
    style = (paragraph.style.name if paragraph.style is not None else "") or ""
    if style.lower() == "title":
        return BlockKind.HEADING, 1
    styled = _DOCX_HEADING_STYLE.match(style)
    if styled:
        return BlockKind.HEADING, int(styled.group(1))
    properties = paragraph._p.pPr
    if style.lower().startswith("list") or (
        properties is not None and properties.numPr is not None
    ):
        return BlockKind.LIST_ITEM, 0
    level = heading_level(text)
    return (BlockKind.HEADING, level) if level else (BlockKind.PARAGRAPH, 0)


def _body_items(document: DocxDocument) -> list[Paragraph | Table]:
    items: list[Paragraph | Table] = []
    for element in document.element.body.iterchildren():
        if element.tag.endswith("}p"):
            items.append(Paragraph(element, document))
        elif element.tag.endswith("}tbl"):
            items.append(Table(element, document))
    return items


def parse_docx(path: str) -> DocumentModel:
    """Read paragraphs and tables of a DOCX in body order."""
    blocks: list[Block] = []
    for item in _body_items(docx.Document(path)):
        if isinstance(item, Table):
            rows = [[normalize_text(cell.text) for cell in row.cells] for row in item.rows]
            markdown = table_to_markdown([row for row in rows if any(row)])
            if markdown:
                blocks.append(_block(len(blocks), BlockKind.TABLE, markdown))
            continue
        text = normalize_text(item.text)
        if text:
            kind, level = _paragraph_kind(item, text)
            blocks.append(_block(len(blocks), kind, text, level))
    return DocumentModel(parser="docx", paginated=False, blocks=blocks)


def parse_text(path: str, markdown: bool) -> DocumentModel:
    """Split a text file on blank lines; Markdown ``#`` headings and list lines are recognised."""
    raw = Path(path).read_text(encoding="utf-8", errors="replace")
    blocks: list[Block] = []
    for paragraph in re.split(r"\n\s*\n", raw):
        lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
        if not lines:
            continue
        md_heading = _MD_HEADING.match(lines[0]) if markdown else None
        if md_heading and len(lines) == 1:
            level, text = len(md_heading.group(1)), normalize_text(md_heading.group(2))
            blocks.append(_block(len(blocks), BlockKind.HEADING, text, level))
        elif all(_LIST_MARKER.match(line) for line in lines):
            for line in lines:
                blocks.append(_block(len(blocks), BlockKind.LIST_ITEM, normalize_text(line)))
        else:
            text = normalize_text(" ".join(lines))
            level = heading_level(text) if len(lines) == 1 else None
            kind = BlockKind.HEADING if level else BlockKind.PARAGRAPH
            blocks.append(_block(len(blocks), kind, text, level or 0))
    return DocumentModel(parser="markdown" if markdown else "text", paginated=False, blocks=blocks)
