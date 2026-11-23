"""BM25 sparse vectors for Vietnamese text, scored by Qdrant.

Terms are lower-cased syllables plus adjacent syllable pairs, so compounds ("văn bằng") and document numbers
("1280/QĐ-ĐHĐN" -> "1280 qđ", "qđ đhđn") match without a word segmenter. Documents carry the BM25 term-frequency
part; the collection's ``idf`` modifier adds the inverse document frequency at query time.
"""

import hashlib
import re
import unicodedata
from collections import Counter

from kira.providers.vector_store import SparseVector

_SYLLABLE = re.compile(r"\w+")
_K1 = 1.2
_B = 0.75
_AVERAGE_TERMS = 500.0  # about a 400-token chunk: syllables plus pairs


def terms(text: str) -> list[str]:
    """Syllables in order, followed by every adjacent pair."""
    syllables = _SYLLABLE.findall(unicodedata.normalize("NFC", text).lower())
    return syllables + [f"{a} {b}" for a, b in zip(syllables, syllables[1:], strict=False)]


def _index(term: str) -> int:
    return int.from_bytes(hashlib.blake2b(term.encode("utf-8"), digest_size=4).digest(), "big")


def encode_document(text: str) -> SparseVector:
    """Saturated, length-normalised term frequencies (the document half of BM25)."""
    counts = Counter(terms(text))
    length = sum(counts.values())
    norm = _K1 * (1 - _B + _B * length / _AVERAGE_TERMS)
    weights: dict[int, float] = {}
    for term, count in counts.items():
        index = _index(term)
        weights[index] = weights.get(index, 0.0) + count * (_K1 + 1) / (count + norm)
    return SparseVector(indices=list(weights), values=list(weights.values()))


def encode_query(text: str) -> SparseVector:
    """One unit weight per distinct query term; Qdrant applies IDF."""
    indices = list(dict.fromkeys(_index(term) for term in terms(text)))
    return SparseVector(indices=indices, values=[1.0] * len(indices))
