"""Deterministic citation check: keep only ``[n]`` markers that point to a source the LLM was given."""

import re

from kira.assistant.citations import MARKER
from kira.capabilities.knowledge.search.schemas import SearchHit


def _citation(number: int, hit: SearchHit) -> dict:
    return {
        "number": number,
        "chunk_id": hit.id,
        "document_id": hit.document_id,
        "filename": hit.filename,
        "chunk_index": hit.chunk_index,
        "page_start": hit.page_start,
        "page_end": hit.page_end,
        "heading_path": hit.heading_path,
        "text": hit.text,
        "score": hit.score,
        "boxes": hit.boxes,
        "document_number": hit.number,
        "title": hit.title,
        "provision": hit.provision,
        "status_name": hit.status_name,
        "source_url": hit.source_url,
    }


def check_citations(answer: str, sources: list[SearchHit]) -> tuple[str, list[dict]]:
    """Answer with invalid markers removed (``[1, 3]`` becomes ``[1][3]``) and the cited sources."""
    cited: set[int] = set()

    def keep_valid(match: re.Match[str]) -> str:
        numbers = [int(number) for number in re.split(r"\s*,\s*", match.group(2))]
        valid = list(dict.fromkeys(n for n in numbers if 1 <= n <= len(sources)))
        cited.update(valid)
        return match.group(1) + "".join(f"[{n}]" for n in valid) if valid else ""

    text = MARKER.sub(keep_valid, answer)
    return text, [_citation(number, sources[number - 1]) for number in sorted(cited)]
