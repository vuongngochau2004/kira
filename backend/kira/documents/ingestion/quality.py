"""Decide whether a page's text layer is usable or the page must be OCR'd.

Heuristics target Vietnamese administrative PDFs whose embedded fonts or legacy encodings (TCVN3, VNI)
produce text without diacritics, placeholder glyphs or mojibake.
"""

import re
from dataclasses import dataclass

OCR_FALLBACK_SCORE = 3

VIETNAMESE_DIACRITICS = set("áàảãạâấầẩẫậăắằẳẵặéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵđĐ")

VIETNAMESE_UNACCENTED_SIGNAL_WORDS = {
    "bach",
    "ban",
    "bo",
    "can",
    "cac",
    "chinh",
    "cho",
    "cong",
    "cua",
    "dao",
    "dai",
    "dan",
    "danh",
    "dieu",
    "dinh",
    "doc",
    "duc",
    "duoc",
    "giao",
    "hoc",
    "hoa",
    "hoat",
    "hoi",
    "khoa",
    "khoan",
    "ly",
    "nam",
    "ngay",
    "nghi",
    "nguoi",
    "phuc",
    "quyet",
    "quy",
    "quan",
    "so",
    "tac",
    "tao",
    "thang",
    "thinh",
    "to",
    "truong",
    "tu",
    "van",
    "ve",
    "viet",
    "xa",
}

MOJIBAKE_OR_PLACEHOLDER_PATTERN = re.compile(r"[□ñ]|[A-Za-z][!&*][A-Za-z]")
HTML_ENTITY_PATTERN = re.compile(r"&(?:amp|quot|lt|gt|nbsp);")

QUALITY_ISSUE_WEIGHTS = {
    "low_quality_text": 3,
    "low_vietnamese_diacritics_ratio": 2,
    "many_unaccented_vietnamese_terms": 2,
    "mojibake_or_placeholder_chars": 2,
    "html_entities_in_text": 1,
    "many_alphanumeric_artifacts": 1,
}


@dataclass
class TextQualityReport:
    """Which damage signals a text layer shows and whether to OCR the page instead."""

    issues: list[str]
    score: int
    should_fallback: bool


def is_low_quality_text(text: str) -> bool:
    """Missing, too short, spaced out letter by letter, or nearly without Vietnamese diacritics."""
    cleaned_text = text.strip()
    if len(cleaned_text) < 10:
        return True

    words = cleaned_text.split()
    if len(words) > 5:
        single_char_words = [w for w in words if len(w) == 1 and w.isalpha()]
        if len(single_char_words) / len(words) > 0.40:
            return True

    total_letters = sum(1 for c in cleaned_text if c.isalpha())
    if total_letters > 20:
        vi_char_count = sum(1 for c in cleaned_text if c.lower() in VIETNAMESE_DIACRITICS)
        if vi_char_count / total_letters < 0.015:
            return True
    return False


def analyze_vietnamese_text_quality(text: str, fallback_score: int = 3) -> TextQualityReport:
    """Analyze whether an extracted Vietnamese text layer should be replaced by OCR.

    Statistical checks detect missing diacritics, placeholder/mojibake characters,
    or leaked HTML entities common in broken Vietnamese text layers.
    """
    issues: list[str] = []
    if is_low_quality_text(text):
        issues.append("low_quality_text")

    words = re.findall(r"[A-Za-zÀ-ỹĐđ]+", text.lower())
    signal_words = [w for w in words if w.isascii() and w in VIETNAMESE_UNACCENTED_SIGNAL_WORDS]

    letter_count = sum(1 for char in text if char.isalpha())
    vi_ratio = 0.0
    if letter_count:
        vi_ratio = sum(1 for char in text if char.lower() in VIETNAMESE_DIACRITICS) / letter_count
    if letter_count > 400 and vi_ratio < 0.06:
        issues.append("low_vietnamese_diacritics_ratio")

    if len(words) > 80 and len(signal_words) / len(words) > 0.18 and vi_ratio < 0.14:
        issues.append("many_unaccented_vietnamese_terms")
    if len(MOJIBAKE_OR_PLACEHOLDER_PATTERN.findall(text)) >= 3:
        issues.append("mojibake_or_placeholder_chars")
    if len(HTML_ENTITY_PATTERN.findall(text)) >= 2:
        issues.append("html_entities_in_text")
    odd_ascii_digit_tokens = re.findall(r"\b[A-Za-z]*\d+[A-Za-z]*\b", text)
    if len(words) > 80 and len(odd_ascii_digit_tokens) / len(words) > 0.03:
        issues.append("many_alphanumeric_artifacts")

    issues = sorted(set(issues))
    score = sum(QUALITY_ISSUE_WEIGHTS.get(issue, 1) for issue in issues)
    return TextQualityReport(
        issues=issues,
        score=score,
        should_fallback=score >= fallback_score or "low_quality_text" in issues,
    )


def needs_ocr(text: str) -> bool:
    """True when a page's text layer is missing or too damaged to trust."""
    return analyze_vietnamese_text_quality(text, fallback_score=OCR_FALLBACK_SCORE).should_fallback
