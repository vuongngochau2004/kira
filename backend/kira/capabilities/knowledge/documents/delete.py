"""Delete a document and the data derived from it."""

import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from kira.capabilities.knowledge.documents.ingest import model_key
from kira.capabilities.knowledge.documents.repository import DocumentRepository
from kira.capabilities.knowledge.documents.schemas import CleanupReport, DocumentNotFoundError
from kira.providers.storage import MinioStorage
from kira.providers.vector_store import QdrantVectorStore

logger = logging.getLogger(__name__)


async def remove_document_data(
    document_id: UUID,
    storage_path: str,
    vector_store: QdrantVectorStore,
    storage: MinioStorage,
) -> CleanupReport:
    """Remove the vectors, the file and the parsed model; every target is tried even if one fails."""
    steps: list[tuple[str, Callable[[], Awaitable[None]]]] = [
        ("qdrant", lambda: vector_store.delete_document(document_id)),
        ("minio", lambda: storage.delete(storage_path)),
        ("minio-model", lambda: storage.delete(model_key(storage_path))),
    ]
    errors: dict[str, str] = {}
    for target, step in steps:
        try:
            await step()
        except Exception as exc:
            logger.exception("Failed to remove %s data of document %s", target, document_id)
            errors[target] = str(exc)
    return CleanupReport(errors)


class DeleteDocument:
    def __init__(
        self,
        repository: DocumentRepository,
        vector_store: QdrantVectorStore,
        storage: MinioStorage,
    ):
        self.repository = repository
        self.vector_store = vector_store
        self.storage = storage

    async def execute(self, document_id: UUID, user_id: UUID) -> CleanupReport:
        """Soft-delete the row, then remove external data; raises ``DocumentNotFoundError``."""
        document = await self.repository.get_document(document_id, user_id)
        if document is None or not await self.repository.delete_document(document_id, user_id):
            raise DocumentNotFoundError(str(document_id))
        return await remove_document_data(
            document_id, document.storage_path, self.vector_store, self.storage
        )

    async def delete_attachments(self, user_id: UUID, conversation_id: UUID) -> None:
        """Delete every attachment of a conversation; a failed target is logged, not raised."""
        for document in await self.repository.conversation_documents(user_id, conversation_id):
            if await self.repository.delete_document(document.id, user_id):
                await remove_document_data(
                    document.id, document.storage_path, self.vector_store, self.storage
                )
