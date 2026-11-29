"""Stage 0 of a legal document imported by URL: read its vbpl.vn page into the original file."""

import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

import httpx

from kira.capabilities.knowledge.documents.ingest import StageResult
from kira.capabilities.knowledge.documents.repository import DocumentRepository
from kira.capabilities.knowledge.documents.vbpl import VbplDocument, VbplError
from kira.constants import DocumentStatus
from kira.providers.storage import MinioStorage

logger = logging.getLogger(__name__)


class FetchLegalDocument:
    """Store the page's full text as the document's HTML file and its metadata as ``legal``."""

    def __init__(
        self,
        repository: DocumentRepository,
        storage: MinioStorage,
        fetch: Callable[[str], Awaitable[VbplDocument]],
    ):
        self.repository = repository
        self.storage = storage
        self.fetch = fetch

    async def execute(self, document_id: UUID, user_id: UUID) -> StageResult:
        document = await self.repository.get_document(document_id, user_id)
        if document is None or document.status == DocumentStatus.CANCELLED.value:
            return StageResult(success=False, error="Document processing cancelled", cancelled=True)
        url = (document.legal or {}).get("source_url")
        if not url:
            return await self._fail(document_id, "Văn bản không có URL vbpl.vn để tải lại.")
        await self.repository.update_document_status(
            document_id=document_id, status=DocumentStatus.PROCESSING.value, stage="fetching"
        )
        try:
            fetched = await self.fetch(url)
        except (VbplError, ValueError) as exc:
            return await self._fail(document_id, str(exc))
        except httpx.HTTPError as exc:
            logger.warning("Fetching %s failed: %s", url, exc)
            return await self._fail(document_id, f"Không tải được trang vbpl.vn: {exc}")
        content = fetched.content_html.encode("utf-8")
        await self.storage.upload(
            document.storage_path, content, content_type="text/html; charset=utf-8"
        )
        name = fetched.legal["number"] or f"vbpl-{fetched.legal['vbpl_id']}"
        await self.repository.record_fetch(document_id, f"{name}.html", len(content), fetched.legal)
        return StageResult(success=True)

    async def _fail(self, document_id: UUID, error: str) -> StageResult:
        await self.repository.update_document_status(
            document_id=document_id, status=DocumentStatus.FAILED.value, error_message=error[:1000]
        )
        return StageResult(success=False, error=error)
