"""Read verified parsed content without requiring the search index."""

import asyncio
import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from kira.assistant.errors import ContextUnavailableError
from kira.assistant.sources import OrderedEntry, SourceRange, SourceRead
from kira.capabilities.knowledge.documents.ingest import model_key
from kira.capabilities.knowledge.documents.ingestion.model import BlockKind, DocumentModel
from kira.constants import DocumentStatus
from kira.db.models import Document
from kira.providers.storage import MinioStorage

MAX_MODEL_BYTES = 16 * 1024 * 1024
# A file sent with the message may still be parsing; the turn waits for it (turn timeout: 180 s).
READ_WAIT_SECONDS = 120
READ_POLL_SECONDS = 1.0
_BEING_READ = {DocumentStatus.UPLOADING.value, DocumentStatus.PROCESSING.value}


class ReadUnavailableError(ContextUnavailableError):
    """A safe message for the owner about the current reading state."""


@dataclass(frozen=True)
class StoredReading:
    digest: str
    model: DocumentModel

    @property
    def location_count(self) -> int:
        return len(self.model.pages) if self.model.paginated else len(self.model.blocks)

    def entries(self, span: SourceRange) -> tuple[list[OrderedEntry], list[int]]:
        expected_unit = "page" if self.model.paginated else "block"
        if span.unit != expected_unit or span.end > self.location_count:
            raise ReadUnavailableError(
                f"Phạm vi không hợp lệ. Tài liệu có {self.location_count} vị trí."
            )
        entries, covered_pages = [], set()
        for index, block in enumerate(self.model.blocks, 1):
            location = block.page if self.model.paginated else index
            if span.start <= location <= span.end and block.text.strip():
                covered_pages.add(block.page)
                if block.kind not in (BlockKind.HEADER, BlockKind.FOOTER):
                    entries.append(OrderedEntry(location, block.id, block.kind, block.text))
        gaps = [
            page.number
            for page in self.model.pages
            if span.start <= page.number <= span.end
            and (page.error or (page.ocr_used and page.number not in covered_pages))
        ]
        return entries, gaps


class PinnedReadings:
    """Read ranges of each document from one stored snapshot for the whole turn."""

    def __init__(self, load: Callable[[Document], Awaitable[StoredReading]]):
        self.load = load
        self._snapshots: dict[UUID, StoredReading] = {}

    async def read(self, document: Document, span: SourceRange | None) -> SourceRead:
        if document.id not in self._snapshots:
            try:
                self._snapshots[document.id] = await self.load(document)
            except (FileNotFoundError, ValueError, TypeError, KeyError) as exc:
                raise ReadUnavailableError("Bản nội dung đã đọc không khả dụng.") from exc
        snapshot = self._snapshots[document.id]
        if not snapshot.location_count:
            raise ReadUnavailableError("Tài liệu đã chọn không có nội dung đọc được.")
        scope = span or SourceRange(
            unit="page" if snapshot.model.paginated else "block",
            start=1,
            end=snapshot.location_count,
        )
        entries, gaps = snapshot.entries(scope)
        return SourceRead(snapshot.digest, scope, entries, gaps)


async def wait_until_read(
    lookup: Callable[[list[UUID]], Awaitable[dict[UUID, Document]]], ids: list[UUID]
) -> dict[UUID, Document]:
    """Look the documents up again until none is still being read, or the wait runs out."""
    deadline = asyncio.get_running_loop().time() + READ_WAIT_SECONDS
    documents = await lookup(ids)
    while any(item.status in _BEING_READ for item in documents.values()):
        if asyncio.get_running_loop().time() >= deadline:
            break
        await asyncio.sleep(READ_POLL_SECONDS)
        documents = await lookup(ids)
    return documents


def ensure_readable(document: Document) -> None:
    if document.stage == "ocr":
        if document.status == DocumentStatus.FAILED.value:
            raise ReadUnavailableError("OCR chưa đọc được tài liệu đã chọn.")
        raise ReadUnavailableError("Tài liệu đã chọn đang chờ đọc bằng OCR.")
    if document.stage == "parsing" or document.status == DocumentStatus.UPLOADING.value:
        raise ReadUnavailableError("Tài liệu đã chọn đang được đọc. Hãy thử lại khi xử lý xong.")
    if document.parser_version is None:
        raise ReadUnavailableError("Tài liệu đã chọn chưa có nội dung đã đọc.")


async def load_stored_model(
    storage: MinioStorage, document: Document, *, max_bytes: int | None = None
) -> StoredReading:
    if max_bytes is None:
        raw = await storage.download(model_key(document.storage_path))
    else:
        raw = await storage.download(model_key(document.storage_path), max_bytes=max_bytes)
    return await asyncio.to_thread(_decode, raw)


def _decode(raw: bytes) -> StoredReading:
    return StoredReading(hashlib.sha256(raw).hexdigest(), DocumentModel.from_json(raw))
