"""Choose the parser for a file type."""

from collections.abc import Awaitable, Callable

from kira.capabilities.knowledge.documents.ingestion.model import DocumentModel
from kira.capabilities.knowledge.documents.ingestion.office import parse_docx, parse_text
from kira.capabilities.knowledge.documents.ingestion.pdf import parse_pdf
from kira.providers.ocr import PaddleOCR

SUPPORTED_TYPES = frozenset({"pdf", "docx", "txt", "md"})


async def parse_file(
    path: str,
    file_type: str,
    ocr: PaddleOCR,
    *,
    on_ocr: Callable[[], Awaitable[None]] | None = None,
) -> DocumentModel:
    """Parse the file at ``path``; ``file_type`` is its lower-case extension."""
    if file_type == "pdf":
        return await parse_pdf(path, ocr, on_ocr=on_ocr)
    if file_type == "docx":
        return parse_docx(path)
    if file_type in {"txt", "md"}:
        return parse_text(path, markdown=file_type == "md")
    raise ValueError(f"Unsupported file type: {file_type}")
