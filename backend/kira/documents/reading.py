"""Read verified parsed content without requiring the search index."""

import asyncio
import hashlib
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kira.constants import DocumentStatus
from kira.db.models import Document
from kira.documents.ingest import model_key
from kira.documents.ingestion.model import BlockKind, DocumentModel
from kira.providers.storage import MinioStorage

MAX_MODEL_BYTES = 16 * 1024 * 1024


class SourceRange(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    unit: Literal["page", "block"]
    start: int = Field(ge=1)
    end: int = Field(ge=1)

    @model_validator(mode="after")
    def valid_range(self) -> "SourceRange":
        if self.end < self.start:
            raise ValueError("range end precedes start")
        return self


class DiagramSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    document_id: UUID
    filename: str = Field(max_length=255)
    snapshot: str = Field(pattern=r"^[a-f0-9]{64}$")
    range: SourceRange


class ReadUnavailableError(ValueError):
    """A safe message for the owner about the current reading state."""


@dataclass(frozen=True)
class OrderedEntry:
    location: int
    block_id: str
    kind: str
    text: str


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
