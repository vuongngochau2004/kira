"""Vietnamese legal structure: Chương > Điều > Khoản > Điểm, and one chunk per article.

Ported from the pre-rebuild legal parser (tag ``pre-rebuild``, ``kira/legal/parser.py``). Quoted text of
an amending law ("Điều 3a. ..." inside “...”) stays inside the clause that quotes it.
"""

import re
from dataclasses import dataclass, field
from enum import StrEnum

from kira.capabilities.knowledge.documents.ingestion.chunk import Chunk, estimate_tokens
from kira.capabilities.knowledge.documents.ingestion.model import BlockKind, DocumentModel

UNBALANCED_QUOTES_WARNING = "unbalanced_quotes"
DUPLICATE_PROVISION_WARNING = "duplicate_provision"

_PREFIX = r"^\s*(?:#{1,6}\s*)?(?:\*\*)?\s*"
_SUFFIX = r"\s*(?:\*\*)?\s*$"
_PAGE_MARKER = re.compile(r"^\s*<!--\s*page\s+(\d+)\s*-->\s*$", re.IGNORECASE)
_CHAPTER = re.compile(
    _PREFIX + r"Chương\s+([IVXLCDM]+|\d+)\b\s*[.:-]?\s*(.*?)" + _SUFFIX, re.IGNORECASE
)
_SECTION = re.compile(
    _PREFIX + r"Mục\s+([IVXLCDM]+|\d+)\b\s*[.:-]?\s*(.*?)" + _SUFFIX, re.IGNORECASE
)
_ARTICLE = re.compile(_PREFIX + r"Điều\s+(\d+[a-zđ]?)\s*[.:]\s*(.*?)" + _SUFFIX, re.IGNORECASE)
_APPENDIX = re.compile(_PREFIX + r"Phụ\s*lục\b", re.IGNORECASE)
_CLAUSE = re.compile(r"^\s*(\d+)\s*\.\s+\S")
_POINT = re.compile(r"^\s*([a-zđ])\s*\)\s+\S")
_LEADING_NUMBER = re.compile(r"\d+")
_SKIPPED = {BlockKind.HEADER, BlockKind.FOOTER}


class LegalParseError(ValueError):
    """The text has no article, so it is not a legal document."""


class ProvisionLevel(StrEnum):
    ARTICLE = "article"
    CLAUSE = "clause"
    POINT = "point"


@dataclass(frozen=True)
class Provision:
    """One article, clause or point with its own text only. ``key`` is e.g. ``D12.K3.a``."""

    key: str
    level: ProvisionLevel
    label: str
    heading: str
    chapter: str | None
    section: str | None  # "Mục 3. ..." inside the chapter
    text: str
    page: int | None
    parent: str | None


@dataclass(frozen=True)
class LegalStructure:
    preamble: str
    provisions: tuple[Provision, ...]
    warnings: tuple[str, ...] = ()


@dataclass
class _Builder:
    key: str
    level: ProvisionLevel
    label: str
    heading: str
    chapter: str | None
    section: str | None
    page: int | None
    parent: str | None
    lines: list[str] = field(default_factory=list)

    def build(self) -> Provision:
        text = "\n".join(self.lines).strip()
        return Provision(
            self.key,
            self.level,
            self.label,
            self.heading,
            self.chapter,
            self.section,
            text,
            self.page,
            self.parent,
        )


class _QuoteTracker:
    """Whether the parser is inside quoted (amended) content."""

    def __init__(self) -> None:
        self._curly_depth = 0
        self._straight_open = False

    @property
    def inside(self) -> bool:
        return self._curly_depth > 0 or self._straight_open

    def feed(self, line: str) -> None:
        self._curly_depth = max(0, self._curly_depth + line.count("“") - line.count("”"))
        if line.count('"') % 2 == 1:
            self._straight_open = not self._straight_open

    def reset(self) -> None:
        self._curly_depth = 0
        self._straight_open = False


class _Parser:
    def __init__(self) -> None:
        self.quotes = _QuoteTracker()
        self.warnings: list[str] = []
        self.builders: dict[str, _Builder] = {}
        self.preamble: list[str] = []
        self.page: int | None = None
        self.chapter: str | None = None
        self.section: str | None = None
        self.awaiting_chapter_title = False
        self.in_appendix = False
        self.article: _Builder | None = None
        self.clause: _Builder | None = None
        self.point: _Builder | None = None

    def warn(self, warning: str) -> None:
        if warning not in self.warnings:
            self.warnings.append(warning)

    def feed(self, line: str) -> None:
        page = _PAGE_MARKER.match(line)
        if page:
            self.page = int(page.group(1))
            return
        if self.in_appendix:
            return
        structural = not self.quotes.inside
        if not structural and self.article and _closes_broken_quote(line, self.article):
            self.quotes.reset()
            self.warn(UNBALANCED_QUOTES_WARNING)
            structural = True
        self.quotes.feed(line)
        if structural and self._structure(line):
            return
        target = self.point or self.clause or self.article
        (target.lines if target else self.preamble).append(line)

    def _structure(self, line: str) -> bool:
        """Start a chapter, article, clause or point; False when ``line`` is body text."""
        if _APPENDIX.match(line):
            self.in_appendix = True
            return True
        chapter = _CHAPTER.match(line)
        if chapter:
            title = chapter.group(2).strip()
            self.chapter = f"Chương {chapter.group(1).upper()}" + (f". {title}" if title else "")
            self.section = None
            self.awaiting_chapter_title = not title
            return True
        section = _SECTION.match(line)
        if section:
            title = section.group(2).strip()
            self.section = f"Mục {section.group(1).upper()}" + (f". {title}" if title else "")
            return True
        article = _ARTICLE.match(line)
        if article:
            number = article.group(1).lower()
            heading = article.group(2).strip()
            label = f"Điều {number}"
            first = f"{label}. {heading}" if heading else label
            built = self._start(f"D{number}", ProvisionLevel.ARTICLE, label, heading, None, first)
            if built:
                self.article, self.clause, self.point = built, None, None
                self.awaiting_chapter_title = False
                return True
        if self.awaiting_chapter_title:
            self.chapter = f"{self.chapter}. {line}"
            self.awaiting_chapter_title = False
            return True
        clause = _CLAUSE.match(line) if self.article else None
        if clause and self.article:
            number = clause.group(1)
            key = f"{self.article.key}.K{number}"
            built = self._start(
                key, ProvisionLevel.CLAUSE, f"Khoản {number}", "", self.article, line
            )
            if built:
                self.clause, self.point = built, None
                return True
        point = _POINT.match(line) if self.clause else None
        if point and self.clause:
            letter = point.group(1).lower()
            key = f"{self.clause.key}.{letter}"
            built = self._start(key, ProvisionLevel.POINT, f"Điểm {letter}", "", self.clause, line)
            if built:
                self.point = built
                return True
        return False

    def _start(
        self,
        key: str,
        level: ProvisionLevel,
        label: str,
        heading: str,
        parent: _Builder | None,
        first_line: str,
    ) -> _Builder | None:
        if key in self.builders:
            self.warn(DUPLICATE_PROVISION_WARNING)
            return None
        chapter = parent.chapter if parent else self.chapter
        section = parent.section if parent else self.section
        builder = _Builder(
            key, level, label, heading, chapter, section, self.page, parent.key if parent else None
        )
        builder.lines.append(first_line)
        self.builders[key] = builder
        return builder


def parse_legal_structure(text: str) -> LegalStructure:
    """Parse legal text into provisions; raises ``LegalParseError`` when it has no article.

    An unclosed quotation mark is assumed to end at the next article of this document.
    """
    parser = _Parser()
    for raw in text.splitlines():
        if line := raw.strip():
            parser.feed(line)
    if parser.quotes.inside:
        parser.warn(UNBALANCED_QUOTES_WARNING)
    provisions = tuple(builder.build() for builder in parser.builders.values())
    if not any(item.level is ProvisionLevel.ARTICLE for item in provisions):
        raise LegalParseError("No article found: this is not a legal document")
    return LegalStructure("\n".join(parser.preamble), provisions, tuple(parser.warnings))


def _closes_broken_quote(line: str, article: _Builder) -> bool:
    """An unquoted heading of the next article means the open quote was never closed."""
    match = _ARTICLE.match(line)
    return match is not None and _number(match.group(1)) == _number(article.label) + 1


def _number(article_id: str) -> int:
    match = _LEADING_NUMBER.search(article_id)
    return int(match.group()) if match else -1


def model_text(model: DocumentModel) -> str:
    """Block texts in reading order with ``<!-- page n -->`` markers for paginated models."""
    lines: list[str] = []
    page = None
    for block in model.blocks:
        if block.kind in _SKIPPED or not block.text.strip():
            continue
        if model.paginated and block.page != page:
            page = block.page
            lines.append(f"<!-- page {page} -->")
        lines.extend(block.text.splitlines())
    return "\n".join(lines)


@dataclass(frozen=True)
class LegalChunk(Chunk):
    """A chunk of one article or clause; ``provision`` is its key, e.g. ``D35.K2``."""

    provision: str = ""


def _children(structure: LegalStructure) -> dict[str, list[Provision]]:
    children: dict[str, list[Provision]] = {}
    for item in structure.provisions:
        if item.parent:
            children.setdefault(item.parent, []).append(item)
    return children


def _full_text(item: Provision, children: dict[str, list[Provision]]) -> str:
    return "\n".join(
        [item.text, *(_full_text(child, children) for child in children.get(item.key, []))]
    )


def legal_chunks(
    model: DocumentModel, title: str, max_tokens: int
) -> tuple[list[Chunk], list[str]]:
    """One chunk per Điều; a longer article is split by Khoản, each led by the article heading.

    Returns the chunks and the parser warnings. Chunk ``heading_path`` is [chapter, section, article and
    heading] and, for a clause chunk, the clause label; the provision key goes into ``provision``.
    """
    structure = parse_legal_structure(model_text(model))
    children = _children(structure)
    chunks: list[Chunk] = []
    articles = [item for item in structure.provisions if item.level is ProvisionLevel.ARTICLE]
    for section, article in enumerate(articles):
        article_path = [
            p for p in (article.chapter, article.section, article.text.splitlines()[0]) if p
        ]
        text = _full_text(article, children)
        clauses = children.get(article.key, [])
        if estimate_tokens(text) <= max_tokens or not clauses:
            pieces = [(article, text, article_path)]
        else:
            intro = article.text.strip()
            pieces = [(article, intro, article_path)] if "\n" in intro else []
            pieces += [
                (
                    clause,
                    f"{article_path[-1]}\n{_full_text(clause, children)}",
                    [*article_path, clause.label],
                )
                for clause in clauses
            ]
        for provision, body, path in pieces:
            chunks.append(_chunk(len(chunks), provision, body, path, section, title))
    return chunks, list(structure.warnings)


def _chunk(
    index: int, provision: Provision, text: str, path: list[str], section: int, title: str
) -> Chunk:
    embedding_text = "\n".join([title, " > ".join(path), text])
    return LegalChunk(
        index=index,
        text=text,
        embedding_text=embedding_text,
        token_count=estimate_tokens(text),
        section=section,
        heading_path=path,
        page_start=provision.page,
        page_end=provision.page,
        provision=provision.key,
    )
