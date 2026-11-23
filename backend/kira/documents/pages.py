"""A user's stored document: page information, page images (citation previews) and the original file."""

import asyncio
import mimetypes
from dataclasses import asdict
from uuid import UUID

import pymupdf

from kira.documents.ingest import model_key
from kira.documents.ingestion.model import DocumentModel
from kira.documents.repository import DocumentRepository
from kira.documents.schemas import DocumentNotFoundError, PageNotAvailableError, StoredFile
from kira.providers.storage import MinioStorage


def _render(data: bytes, page: int, zoom: float) -> bytes:
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        if not 1 <= page <= len(pdf):
            raise PageNotAvailableError(f"page {page} of {len(pdf)}")
        return pdf[page - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")


class DocumentPages:
    def __init__(self, repository: DocumentRepository, storage: MinioStorage):
        self.repository = repository
        self.storage = storage

    async def _document(self, document_id: UUID, user_id: UUID):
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

    async def list(self, document_id: UUID, user_id: UUID) -> list[dict]:
        """Every page with how its text was read (OCR, confidence, error); empty before parsing."""
        document = await self._document(document_id, user_id)
        if document.parser_version is None:
            return []
        try:
            model = DocumentModel.from_json(await self._download(model_key(document.storage_path)))
        except DocumentNotFoundError:
            return []
        return [asdict(page) for page in model.pages]

    async def render(self, document_id: UUID, user_id: UUID, page: int, zoom: float) -> bytes:
        """PNG of one PDF page; PDF points times ``zoom`` gives pixels (bbox coordinates match)."""
        document = await self._document(document_id, user_id)
        if document.file_type.lower() != "pdf":
            raise PageNotAvailableError("only PDF documents have page images")
        data = await self._download(document.storage_path)
        return await asyncio.to_thread(_render, data, page, zoom)

    async def original(self, document_id: UUID, user_id: UUID) -> StoredFile:
        """The uploaded file as the user sent it."""
        document = await self._document(document_id, user_id)
        media_type, _ = mimetypes.guess_type(document.filename)
        return StoredFile(
            filename=document.filename,
            data=await self._download(document.storage_path),
            media_type=media_type or "application/octet-stream",
        )
