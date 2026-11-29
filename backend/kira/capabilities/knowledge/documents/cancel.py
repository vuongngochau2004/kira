"""Cancel a document that is still being processed."""

import logging
from uuid import UUID

from kira.capabilities.knowledge.documents.delete import remove_document_data
from kira.capabilities.knowledge.documents.repository import DocumentRepository
from kira.capabilities.knowledge.documents.schemas import (
    CleanupReport,
    DocumentConflictError,
    DocumentNotFoundError,
)
from kira.constants import DocumentStatus
from kira.providers.storage import MinioStorage
from kira.providers.vector_store import QdrantVectorStore
from kira.worker import CeleryTaskQueue

logger = logging.getLogger(__name__)

CANCEL_REASON = "Processing cancelled by user"


class CancelDocument:
    def __init__(
        self,
        repository: DocumentRepository,
        vector_store: QdrantVectorStore,
        storage: MinioStorage,
        task_queue: CeleryTaskQueue,
    ):
        self.repository = repository
        self.vector_store = vector_store
        self.storage = storage
        self.task_queue = task_queue

    async def execute(self, document_id: UUID, user_id: UUID) -> CleanupReport:
        """Revoke the task, mark the document cancelled and remove partial data.

        Raises ``DocumentNotFoundError``, or ``DocumentConflictError`` for a completed document.
        Cancelling a cancelled document does nothing.
        """
        document = await self.repository.get_document(document_id, user_id)
        if document is None:
            raise DocumentNotFoundError(str(document_id))
        if document.status == DocumentStatus.CANCELLED.value:
            return CleanupReport()
        if document.status == DocumentStatus.COMPLETED.value:
            raise DocumentConflictError("Completed documents cannot be cancelled")

        if document.processing_task_id:
            try:
                self.task_queue.revoke(document.processing_task_id)
            except Exception:
                logger.warning("Failed to revoke task of document %s", document_id, exc_info=True)
        if not await self.repository.cancel_document(document_id, user_id, CANCEL_REASON):
            raise DocumentConflictError("Document could not be cancelled")
        return await remove_document_data(
            document_id, document.storage_path, self.vector_store, self.storage
        )
