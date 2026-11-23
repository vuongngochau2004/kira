"""Text normalisation shared by ingestion and search."""

import re
import unicodedata


def normalize_text(text: str) -> str:
    """NFC-compose Vietnamese diacritics and collapse all whitespace to single spaces."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()
