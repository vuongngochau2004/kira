"""Split a ``DocumentModel`` into retrieval chunks along its structure.

A section starts at every heading. Blocks of a section are packed into chunks up to ``max_tokens``
without splitting a block; only a block that alone exceeds the budget is split (paragraphs by sentence,
tables by row with the header repeated). Headers and footers are skipped.
"""

import re
from dataclasses import dataclass, field

from kira.capabilities.knowledge.documents.ingestion.model import Block, BlockKind, DocumentModel

_TOKEN = re.compile(r"\w+|[^\w\s]")
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")
_SKIPPED = {BlockKind.HEADER, BlockKind.FOOTER}
# "Nơi nhận" opens the distribution list and signature block of an administrative document.
_SIGNATURE_START = re.compile(r"^nơi nhận\b", re.IGNORECASE)
_CONTENT_HEADING_LEVEL = 3  # Mục / Điều headings without body text are kept as chunks


def estimate_tokens(text: str) -> int:
    """Words/syllables plus punctuation: close to XLM-R (bge-m3) token counts for Vietnamese."""
    return len(_TOKEN.findall(text))


@dataclass(frozen=True)
class Chunk:
    """One retrieval unit with everything a citation needs."""

    index: int
    text: str  # what the reader and the LLM see
    embedding_text: str  # title and heading path prepended, so the vector knows the context
    token_count: int
    section: int
    heading_path: list[str] = field(default_factory=list)
    page_start: int | None = None
    page_end: int | None = None
    boxes: list[dict] = field(default_factory=list)  # [{"page": n, "bbox": [x0, y0, x1, y1]}]


@dataclass(frozen=True)
class _Piece:
    text: str
    block: Block


def _split_words(text: str, max_tokens: int) -> list[str]:
    parts, current = [], []
    for word in text.split():
        if current and estimate_tokens(" ".join([*current, word])) > max_tokens:
            parts.append(" ".join(current))
            current = []
        current.append(word)
    return [*parts, " ".join(current)] if current else parts


def _split_paragraph(text: str, max_tokens: int) -> list[str]:
    parts: list[str] = []
    current = ""
    for sentence in _SENTENCE_END.split(text):
        if estimate_tokens(sentence) > max_tokens:
            if current:
                parts.append(current)
                current = ""
            parts.extend(_split_words(sentence, max_tokens))
            continue
        candidate = f"{current} {sentence}".strip()
        if current and estimate_tokens(candidate) > max_tokens:
            parts.append(current)
            candidate = sentence
        current = candidate
    return [*parts, current] if current else parts


def _split_table(text: str, max_tokens: int) -> list[str]:
    lines = text.splitlines()
    header, rows = lines[:2], lines[2:]
    parts, current = [], list(header)
    for row in rows:
        if len(current) > len(header) and estimate_tokens("\n".join([*current, row])) > max_tokens:
            parts.append("\n".join(current))
            current = list(header)
        current.append(row)
    if len(current) > len(header):
        parts.append("\n".join(current))
    return parts


def _pieces(block: Block, max_tokens: int) -> list[_Piece]:
    if estimate_tokens(block.text) <= max_tokens:
        return [_Piece(block.text, block)]
    if block.kind is BlockKind.TABLE:
        texts = _split_table(block.text, max_tokens)
    else:
        texts = _split_paragraph(block.text, max_tokens)
    return [_Piece(text, block) for text in texts]


def _join(pieces: list[_Piece]) -> str:
    text = pieces[0].text
    for previous, piece in zip(pieces, pieces[1:], strict=False):
        same_block = piece.block is previous.block and piece.block.kind is not BlockKind.TABLE
        text += (" " if same_block else "\n\n") + piece.text
    return text


def _pack(pieces: list[_Piece], max_tokens: int, first_reserve: int) -> list[list[_Piece]]:
    """Greedy packing; the first group leaves ``first_reserve`` tokens for the section heading."""
    groups: list[list[_Piece]] = []
    current: list[_Piece] = []
    for piece in pieces:
        limit = max_tokens - (first_reserve if not groups else 0)
        if current and estimate_tokens(_join([*current, piece])) > limit:
            groups.append(current)
            current = []
        current.append(piece)
    return [*groups, current] if current else groups


@dataclass
class _Section:
    path: list[str]
    heading: Block | None = None
    blocks: list[Block] = field(default_factory=list)


def _body(blocks: list[Block], paginated: bool) -> list[Block]:
    """Blocks worth retrieving: no headers/footers and no signature block.

    The signature block runs from "Nơi nhận" to the end of its page; without pages (DOCX, text) it
    ends at the next heading, so an attached regulation after the signature is still indexed.
    """
    body: list[Block] = []
    signature: Block | None = None
    for block in blocks:
        if signature is not None:
            same_page = paginated and block.page == signature.page
            before_heading = not paginated and block.kind is not BlockKind.HEADING
            if same_page or before_heading:
                continue
            signature = None
        if _SIGNATURE_START.match(block.text):
            signature = block
        elif block.kind not in _SKIPPED:
            body.append(block)
    return body


def _sections(blocks: list[Block], paginated: bool) -> list[_Section]:
    """Group body blocks under their heading path; each heading opens a new section."""
    stack: list[tuple[int, str]] = []
    sections = [_Section(path=[])]
    for block in _body(blocks, paginated):
        if block.kind is BlockKind.HEADING:
            level = block.level or 1
            stack = [entry for entry in stack if entry[0] < level] + [(level, block.text)]
            sections.append(_Section(path=[text for _, text in stack], heading=block))
        else:
            sections[-1].blocks.append(block)
    return sections


def _section_groups(section: _Section, max_tokens: int) -> list[tuple[str, list[Block]]]:
    """(text, blocks) per chunk; the first chunk starts with the heading line."""
    heading = section.heading
    if not section.blocks:
        # A one-line article ("Điều 3. ... chịu trách nhiệm thi hành.") is content, a bare title is not.
        keep = heading is not None and heading.level >= _CONTENT_HEADING_LEVEL
        return [(heading.text, [heading])] if keep and heading else []
    reserve = estimate_tokens(heading.text) if heading else 0
    pieces = [piece for block in section.blocks for piece in _pieces(block, max_tokens - reserve)]
    groups = []
    for position, group in enumerate(_pack(pieces, max_tokens, reserve)):
        text = _join(group)
        blocks = list(dict.fromkeys(piece.block for piece in group))
        if position == 0 and heading is not None:
            text, blocks = f"{heading.text}\n{text}", [heading, *blocks]
        groups.append((text, blocks))
    return groups


def chunk_document(model: DocumentModel, title: str, max_tokens: int) -> list[Chunk]:
    """Chunks of ``model`` in reading order; ``title`` is prepended to the embedding text."""
    chunks: list[Chunk] = []
    for number, section in enumerate(_sections(model.blocks, model.paginated)):
        context = "\n".join(part for part in (title, " > ".join(section.path)) if part)
        for text, blocks in _section_groups(section, max_tokens):
            pages = [block.page for block in blocks]
            chunks.append(
                Chunk(
                    index=len(chunks),
                    text=text,
                    embedding_text=f"{context}\n\n{text}" if context else text,
                    token_count=estimate_tokens(text),
                    section=number,
                    heading_path=section.path,
                    page_start=min(pages) if model.paginated else None,
                    page_end=max(pages) if model.paginated else None,
                    boxes=[
                        {"page": block.page, "bbox": list(block.bbox)}
                        for block in blocks
                        if block.bbox is not None
                    ],
                )
            )
    return chunks
