"""Parse an HTML document body (the full text of a vbpl.vn page) into a ``DocumentModel``.

Every paragraph-like element becomes one block, in reading order; a table becomes a Markdown table.
There are no pages: the model is not paginated, like DOCX.
"""

from html.parser import HTMLParser
from pathlib import Path

from kira.capabilities.knowledge.documents.ingestion.headings import heading_level
from kira.capabilities.knowledge.documents.ingestion.model import Block, BlockKind, DocumentModel
from kira.capabilities.knowledge.documents.ingestion.office import table_to_markdown
from kira.capabilities.knowledge.text import normalize_text

_BLOCKS = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote"}
_IGNORED = {"script", "style", "head", "title"}


class _Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self._text: list[str] = []
        self._ignored = 0
        self._list_item = False
        self._rows: list[list[str]] | None = None
        self._cell: list[str] | None = None
        self._table_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _IGNORED:
            self._ignored += 1
        elif tag == "table":
            self._table_depth += 1
            if self._table_depth == 1:
                self._flush()
                self._rows = []
        elif self._rows is not None and self._table_depth == 1 and tag == "tr":
            self._rows.append([])
        elif self._rows is not None and self._table_depth == 1 and tag in ("td", "th"):
            self._cell = []
        elif tag == "br":
            self._add("\n")
        elif tag in _BLOCKS and self._cell is None:
            self._flush()
            self._list_item = tag == "li"

    def handle_endtag(self, tag: str) -> None:
        if tag in _IGNORED:
            self._ignored = max(0, self._ignored - 1)
        elif tag == "table":
            self._table_depth -= 1
            if self._table_depth == 0 and self._rows is not None:
                self._table(self._rows)
                self._rows = None
        elif tag in ("td", "th") and self._cell is not None and self._rows:
            self._rows[-1].append(normalize_text(" ".join("".join(self._cell).split())))
            self._cell = None
        elif tag in _BLOCKS and self._cell is None:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self._ignored:
            self._add(data)

    def _add(self, text: str) -> None:
        (self._cell if self._cell is not None else self._text).append(text)

    def _flush(self) -> None:
        lines = [" ".join(line.split()) for line in "".join(self._text).split("\n")]
        text = normalize_text("\n".join(line for line in lines if line))
        self._text = []
        if not text:
            return
        level = heading_level(text) if "\n" not in text else None
        if level:
            kind = BlockKind.HEADING
        else:
            kind = BlockKind.LIST_ITEM if self._list_item else BlockKind.PARAGRAPH
        self._append(kind, text, level or 0)

    def _table(self, rows: list[list[str]]) -> None:
        markdown = table_to_markdown([row for row in rows if any(row)])
        if markdown:
            self._append(BlockKind.TABLE, markdown)

    def _append(self, kind: BlockKind, text: str, level: int = 0) -> None:
        index = len(self.blocks)
        self.blocks.append(Block(id=f"p1-b{index}", page=1, kind=kind, text=text, level=level))

    def close(self) -> None:
        super().close()
        self._flush()


def parse_html_text(html: str) -> DocumentModel:
    collector = _Collector()
    collector.feed(html)
    collector.close()
    return DocumentModel(parser="html", paginated=False, blocks=collector.blocks)


def parse_html(path: str) -> DocumentModel:
    return parse_html_text(Path(path).read_text(encoding="utf-8", errors="replace"))
