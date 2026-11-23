"""The structured form of an uploaded document: pages and layout blocks.

Every parser produces a ``DocumentModel``; chunking reads only this model. It is stored as JSON next to
the original file so chunking or embeddings can be redone without parsing (or OCR) again.
"""

import json
from dataclasses import asdict, dataclass, field
from enum import StrEnum

PARSER_VERSION = 1

BBox = tuple[float, float, float, float]  # x0, y0, x1, y1 in PDF points, origin top-left


class BlockKind(StrEnum):
    """Layout role of a block. Headers and footers are kept but never chunked."""

    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST_ITEM = "list_item"
    TABLE = "table"
    HEADER = "header"
    FOOTER = "footer"


@dataclass(frozen=True)
class Block:
    """One layout unit: a heading, a paragraph, a list item or a table (as Markdown)."""

    id: str
    page: int
    kind: BlockKind
    text: str
    level: int = 0  # heading depth: 1 = top level
    bbox: BBox | None = None


@dataclass(frozen=True)
class Page:
    """Page geometry and how its text was obtained."""

    number: int  # 1-based
    width: float
    height: float
    ocr_used: bool = False
    ocr_confidence: float | None = None
    error: str | None = None  # why the page has no (or only text-layer) text, e.g. OCR failure


@dataclass
class DocumentModel:
    """Pages and reading-ordered blocks of one document."""

    parser: str
    paginated: bool  # False for DOCX/TXT: page numbers are not meaningful for citations
    pages: list[Page] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    version: int = PARSER_VERSION

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def ocr_page_count(self) -> int:
        return sum(1 for page in self.pages if page.ocr_used)

    @property
    def has_text(self) -> bool:
        return any(block.text.strip() for block in self.blocks)

    def to_json(self) -> bytes:
        return json.dumps(asdict(self), ensure_ascii=False).encode("utf-8")

    @classmethod
    def from_json(cls, raw: bytes | str) -> "DocumentModel":
        data = json.loads(raw)
        return cls(
            parser=data["parser"],
            paginated=data["paginated"],
            version=data.get("version", PARSER_VERSION),
            pages=[Page(**page) for page in data["pages"]],
            blocks=[
                Block(
                    id=block["id"],
                    page=block["page"],
                    kind=BlockKind(block["kind"]),
                    text=block["text"],
                    level=block.get("level", 0),
                    bbox=tuple(block["bbox"]) if block.get("bbox") else None,  # type: ignore[arg-type]
                )
                for block in data["blocks"]
            ],
        )
