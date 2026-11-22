"""Split cleaned document text into token-bounded chunks."""

from kira.config import settings
from kira.documents.processing.chunking.recursive import chunk_recursive
from kira.documents.processing.models import Chunk
from kira.documents.processing.token_counter import get_encoding


def chunk_document(
    text: str,
    document_id: str = "",
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
    encoding_name: str = "cl100k_base",
    page_number: int | None = None,
) -> list[Chunk]:
    """Split document text into paragraph-aware chunks with token overlap."""
    if not text.strip():
        return []
    return chunk_recursive(
        text=text,
        document_id=document_id,
        chunk_size=chunk_size or settings.chunk_size,
        chunk_overlap=chunk_overlap if chunk_overlap is not None else settings.chunk_overlap,
        encoding=get_encoding(encoding_name),
        page_number=page_number,
    )
