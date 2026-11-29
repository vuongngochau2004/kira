"""Admin operations on the shared legal corpus: add by URL or file, refresh, correct, delete."""

import uuid
from uuid import UUID

from kira.capabilities.knowledge.documents.delete import DeleteDocument
from kira.capabilities.knowledge.documents.ingest import validity_payload
from kira.capabilities.knowledge.documents.repository import DocumentRepository
from kira.capabilities.knowledge.documents.schemas import CleanupReport
from kira.capabilities.knowledge.documents.upload import UploadDocument
from kira.capabilities.knowledge.documents.vbpl import source_url, vbpl_id
from kira.capabilities.knowledge.legal.schemas import (
    VALIDITY_NAMES,
    LegalDocumentBusyError,
    LegalDocumentNotFoundError,
)
from kira.db.models import Document
from kira.providers.vector_store import QdrantVectorStore


class LegalCorpus:
    def __init__(
        self,
        repository: DocumentRepository,
        upload: UploadDocument,
        delete: DeleteDocument,
        vector_store: QdrantVectorStore,
    ):
        self.repository = repository
        self.upload = upload
        self.delete_document = delete
        self.vector_store = vector_store

    async def add_url(self, url: str, admin_id: UUID) -> Document:
        """A new document to fetch, or the one already imported from that page, claimed for a refresh.

        Raises ``VbplError`` for a URL that is not a vbpl.vn document page.
        """
        document_id = vbpl_id(url)
        existing = await self.repository.find_legal(document_id)
        if existing is not None:
            await self._claim(existing, "fetching")
            return existing
        return await self.repository.create_document(
            user_id=admin_id,
            filename=f"vbpl-{document_id}.html",
            file_type="html",
            file_size=0,
            storage_path=f"legal/{uuid.uuid4()}.html",
            legal={"source_url": source_url(document_id), "vbpl_id": document_id},
        )

    async def add_file(
        self,
        admin_id: UUID,
        filename: str,
        file_type: str,
        content: bytes,
        content_type: str,
        metadata: dict,
    ) -> Document:
        status = metadata.get("status") or "CHL"
        legal = metadata | {"status": status, "status_name": VALIDITY_NAMES[status]}
        return await self.upload.execute(
            user_id=admin_id,
            filename=filename,
            file_type=file_type,
            content=content,
            content_type=content_type,
            legal=legal,
        )

    async def list(self) -> list[Document]:
        return await self.repository.list_legal()

    async def refresh(self, document_id: UUID) -> tuple[Document, str]:
        """Claim a document to run again: fetch for a vbpl.vn page, parse for an uploaded file."""
        document = await self._document(document_id)
        stage = "fetching" if (document.legal or {}).get("source_url") else "parsing"
        await self._claim(document, stage)
        return document, stage

    async def update(self, document_id: UUID, status: str | None, replaced_by: str | None) -> dict:
        """Correct the validity or the replacement note; search follows without re-indexing."""
        values: dict = {}
        if status is not None:
            values |= {"status": status, "status_name": VALIDITY_NAMES[status]}
        if replaced_by is not None:
            values["replaced_by"] = replaced_by.strip() or None
        legal = await self.repository.update_legal(document_id, values)
        if legal is None:
            raise LegalDocumentNotFoundError(str(document_id))
        await self.vector_store.set_payload(document_id, validity_payload(legal))
        return legal

    async def delete(self, document_id: UUID) -> CleanupReport:
        document = await self._document(document_id)
        return await self.delete_document.execute(document.id, document.user_id)

    async def _document(self, document_id: UUID) -> Document:
        document = await self.repository.get_legal(document_id)
        if document is None:
            raise LegalDocumentNotFoundError(str(document_id))
        return document

    async def _claim(self, document: Document, stage: str) -> None:
        if not await self.repository.claim_for_processing(document.id, document.user_id, stage):
            raise LegalDocumentBusyError(str(document.id))
