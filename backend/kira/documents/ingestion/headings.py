"""Text-only heading detection for Vietnamese administrative documents.

Works on any line regardless of how it was obtained (text layer, OCR, DOCX, TXT). Layout parsers add their
own font-size signal on top of this.

Levels: 1 = Phần / Phụ lục / an all-caps title, 2 = Chương / Roman numeral section, 3 = Mục, 4 = Điều.
"""

import re
import unicodedata

_MAX_HEADING_CHARS = 120
_MAX_CAPS_TITLE_CHARS = 80

_STRUCTURAL = [
    (re.compile(r"^(phần|phụ\s*lục)\b", re.IGNORECASE), 1),
    (re.compile(r"^chương\s+([ivxlc]+|\d+)\b", re.IGNORECASE), 2),
    (re.compile(r"^mục\s+(\d+|[ivxlc]+)\b", re.IGNORECASE), 3),
    (re.compile(r"^điều\s+\d+[a-zđ]?\s*[.:]", re.IGNORECASE), 4),
]
_ROMAN_SECTION = re.compile(r"^[IVXLC]+\.\s+(?P<title>.+)$")
# Signature block and distribution list lines: upper case, but never section titles.
_SIGNATURE = re.compile(r"^((kt|tm|tl|tuq|q)\.\s|phó\s|nơi nhận)", re.IGNORECASE)

# Lines printed at the top of every administrative document; never headings.
_BOILERPLATE = {
    "cộng hòa xã hội chủ nghĩa việt nam",
    "cộng hoà xã hội chủ nghĩa việt nam",
    "độc lập - tự do - hạnh phúc",
    "độc lập – tự do – hạnh phúc",
}


def normalize_text(text: str) -> str:
    """NFC-compose Vietnamese diacritics and collapse all whitespace to single spaces."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def _is_upper(text: str) -> bool:
    letters = [char for char in text if char.isalpha()]
    return len(letters) >= 3 and sum(char.isupper() for char in letters) / len(letters) >= 0.9


def structural_level(text: str) -> int | None:
    """Level of a numbered structural heading (Phần, Chương, Mục, Điều, Phụ lục), else ``None``."""
    line = normalize_text(text)
    if len(line) > _MAX_HEADING_CHARS:
        return None
    for pattern, level in _STRUCTURAL:
        if pattern.match(line):
            return level
    return None


def heading_level(text: str) -> int | None:
    """Heading level of a single line of text, or ``None`` if it reads as body text."""
    line = normalize_text(text)
    if not line or len(line) > _MAX_HEADING_CHARS or line.lower() in _BOILERPLATE:
        return None

    structural = structural_level(line)
    if structural is not None:
        return structural
    if _SIGNATURE.match(line):
        return None

    roman = _ROMAN_SECTION.match(line)
    if roman and _is_upper(roman.group("title")):
        return 2

    if len(line) <= _MAX_CAPS_TITLE_CHARS and _is_upper(line) and not line.endswith((";", ",")):
        return 1
    return None
