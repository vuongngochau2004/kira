"""Store an uploaded file and create its document row."""

import logging
import uuid
from pathlib import Path

from kira.capabilities.knowledge.documents.repository import DocumentRepository
from kira.db.models import Document
from kira.providers.storage import MinioStorage

logger = logging.getLogger(__name__)


def storage_path(user_id: uuid.UUID, filename: str) -> str:
    """``<user>/<random>.<ext>``: object keys never contain the user's file name."""
    extension = Path(filename).suffix.lstrip(".").lower() or "bin"
    return f"{user_id}/{uuid.uuid4()}.{extension}"


class UploadDocument:
    def __init__(self, repository: DocumentRepository, storage: MinioStorage):
        self.repository = repository
        self.storage = storage

    async def execute(
        self,
        user_id: uuid.UUID,
        filename: str,
        file_type: str,
        content: bytes,
        content_type: str,
        conversation_id: uuid.UUID | None = None,
        legal: dict | None = None,
    ) -> Document:
        key = storage_path(user_id, filename)
        await self.storage.upload(key=key, data=content, content_type=content_type)
        logger.info("Stored upload %s for user %s as %s", filename, user_id, key)
        return await self.repository.create_document(
            user_id=user_id,
            filename=filename,
            file_type=file_type,
            file_size=len(content),
            storage_path=key,
            conversation_id=conversation_id,
            legal=legal,
        )
