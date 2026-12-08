"""Search results and the search request body."""

from dataclasses import dataclass, field

from pydantic import BaseModel, Field


@dataclass(frozen=True)
class SearchHit:
    """One retrieved chunk with what a citation needs."""

    id: str
    document_id: str
    filename: str
    chunk_index: int
    section: int
    text: str
    score: float  # reranker relevance, or the fused rank score when reranking failed
    reranked: bool
    page_start: int | None = None
    page_end: int | None = None
    heading_path: list[str] = field(default_factory=list)
    boxes: list[dict] = field(default_factory=list)  # [{"page": n, "bbox": [x0, y0, x1, y1]}]
    number: str = ""  # số hiệu of the legal document
    title: str = ""
    provision: str = ""  # article or clause key, e.g. "D35" or "D35.K2"
    status_name: str = ""  # validity as vbpl.vn names it, e.g. "Còn hiệu lực"
    source_url: str = ""  # the document page on vbpl.vn; empty for an uploaded file


class SearchRequest(BaseModel):
    """Body of ``POST /search``."""

    query: str = Field(..., min_length=1, max_length=1000)
    limit: int = Field(default=8, ge=1, le=20)
