"""A user's stored document: page information, page images, its text and the original file."""

import asyncio
import mimetypes
import re
from dataclasses import asdict
from uuid import UUID

import pymupdf

from kira.capabilities.knowledge.documents.ingestion.model import BlockKind, DocumentModel
from kira.capabilities.knowledge.documents.reading import load_stored_model
from kira.capabilities.knowledge.documents.repository import DocumentRepository
from kira.capabilities.knowledge.documents.schemas import (
    DocumentNotFoundError,
    PageContent,
    PageNotAvailableError,
    PageUnreadableError,
    StoredFile,
)
from kira.db.models import Document
from kira.providers.storage import MinioStorage


def _render(data: bytes, page: int, zoom: float) -> bytes:
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        if not 1 <= page <= len(pdf):
            raise PageNotAvailableError(f"page {page} of {len(pdf)}")
        return pdf[page - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")


# A list item that already carries its marker ("1.", "a)", "-", "•") keeps it.
LIST_MARKER = re.compile(r"^(\d+|[a-zA-Z])[.)]\s|^[-*+•]\s")


def _markdown(model: DocumentModel) -> str:
    lines = []
    for block in model.blocks:
        text = block.text.strip()
        if not text or block.kind in (BlockKind.HEADER, BlockKind.FOOTER):
            continue
        if block.kind == BlockKind.HEADING:
            text = f"{'#' * min(max(block.level, 1), 6)} {text}"
        elif block.kind == BlockKind.LIST_ITEM and not LIST_MARKER.match(text):
            text = f"- {text}"
        lines.append(text)
    return "\n\n".join(lines)


class DocumentPages:
    def __init__(self, repository: DocumentRepository, storage: MinioStorage):
        self.repository = repository
        self.storage = storage

    async def _document(self, document_id: UUID, user_id: UUID) -> Document:
        document = await self.repository.get_document(document_id=document_id, user_id=user_id)
        if document is None:
            raise DocumentNotFoundError(str(document_id))
        return document

    async def _download(self, key: str) -> bytes:
        # A cancelled document keeps its row but its stored objects are removed.
        try:
            return await self.storage.download(key)
        except FileNotFoundError as exc:
            raise DocumentNotFoundError(key) from exc

    async def _model(self, document: Document) -> DocumentModel:
        if document.parser_version is None:
            raise PageNotAvailableError("document has not been parsed")
        try:
            return (await load_stored_model(self.storage, document)).model
        except FileNotFoundError as exc:
            raise PageNotAvailableError("stored document model is unavailable") from exc

    async def list(self, document_id: UUID, user_id: UUID) -> list[dict]:
        """Every page with how its text was read (OCR, confidence, error); empty before parsing."""
        document = await self._document(document_id, user_id)
        try:
            model = await self._model(document)
        except PageNotAvailableError:
            return []
        return [asdict(page) for page in model.pages]

    async def render(self, document_id: UUID, user_id: UUID, page: int, zoom: float) -> bytes:
        """PNG of one PDF page; PDF points times ``zoom`` gives pixels (bbox coordinates match)."""
        document = await self._document(document_id, user_id)
        if document.file_type.lower() != "pdf":
            raise PageNotAvailableError("only PDF documents have page images")
        data = await self._download(document.storage_path)
        return await asyncio.to_thread(_render, data, page, zoom)

    async def read(self, document_id: UUID, user_id: UUID, page: int) -> PageContent:
        """Read one physical page from the owner's stored document model."""
        document = await self._document(document_id, user_id)
        model = await self._model(document)
        if not model.paginated:
            raise PageNotAvailableError("document has no physical pages")
        info = next((item for item in model.pages if item.number == page), None)
        if page < 1 or info is None:
            raise PageNotAvailableError(f"page {page} of {model.page_count}")
        blocks = [block for block in model.blocks if block.page == page and block.text.strip()]
        if not blocks:
            raise PageUnreadableError(info.error or f"page {page} has no readable text")
        return PageContent(
            number=page,
            filename=document.filename,
            blocks=blocks,
            ocr_used=info.ocr_used,
            ocr_confidence=info.ocr_confidence,
            error=info.error,
        )

    async def text(self, document_id: UUID, user_id: UUID) -> str:
        """The parsed document as Markdown, for showing a file the browser cannot display."""
        document = await self._document(document_id, user_id)
        return _markdown(await self._model(document))

    async def original(self, document_id: UUID, user_id: UUID) -> StoredFile:
        """The uploaded file as the user sent it."""
        document = await self._document(document_id, user_id)
        media_type, _ = mimetypes.guess_type(document.filename)
        return StoredFile(
            filename=document.filename,
            data=await self._download(document.storage_path),
            media_type=media_type or "application/octet-stream",
        )
