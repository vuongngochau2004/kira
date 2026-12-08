"""Two-stage ingestion of an uploaded document.

1. ``ParseDocument``: original file -> ``DocumentModel`` (layout + OCR), stored as JSON next to the file.
2. ``IndexDocument``: ``DocumentModel`` -> chunks -> embeddings -> Qdrant + chunk rows.

Stage 2 reads only the stored model, so chunking or embeddings can be redone without OCR. Both stages
are idempotent and stop when the user cancelled the document.
"""

import logging
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from kira.capabilities.knowledge.documents.ingestion.chunk import Chunk, chunk_document
from kira.capabilities.knowledge.documents.ingestion.legal import legal_chunks
from kira.capabilities.knowledge.documents.ingestion.model import DocumentModel
from kira.capabilities.knowledge.documents.ingestion.parse import parse_file
from kira.capabilities.knowledge.documents.repository import DocumentRepository
from kira.capabilities.knowledge.search.sparse import encode_document
from kira.constants import ERR_NO_CHUNKS, ERR_NO_CONTENT, DocumentStatus
from kira.providers.embedding import TEIEmbedding
from kira.providers.ocr import PaddleOCR
from kira.providers.storage import MinioStorage
from kira.providers.vector_store import QdrantVectorStore, VectorDocument

logger = logging.getLogger(__name__)

MODEL_SUFFIX = ".model.json"


def model_key(storage_path: str) -> str:
    """Object key of the stored ``DocumentModel`` for an uploaded file."""
    return f"{storage_path}{MODEL_SUFFIX}"


@dataclass(frozen=True)
class StageResult:
    success: bool
    error: str | None = None
    cancelled: bool = False
    chunk_count: int | None = None
    needs_index: bool = False  # only legal-corpus documents are indexed


_CANCELLED = StageResult(success=False, error="Document processing cancelled", cancelled=True)


async def _active_document(repository: DocumentRepository, document_id: UUID, user_id: UUID):
    document = await repository.get_document(document_id=document_id, user_id=user_id)
    if document is None or document.status == DocumentStatus.CANCELLED.value:
        return None
    return document


async def _unindex(
    repository: DocumentRepository, vector_store: QdrantVectorStore, document_id: UUID
) -> None:
    """Remove vectors and chunk rows, so a failed or cancelled document is never searched."""
    try:
        await vector_store.delete_document(document_id)
        await repository.replace_chunks(document_id, [])
    except Exception:
        logger.warning("Failed to unindex document %s", document_id, exc_info=True)


async def _fail(
    repository: DocumentRepository,
    vector_store: QdrantVectorStore,
    document_id: UUID,
    error: str,
    *,
    stage: str | None = None,
) -> StageResult:
    await _unindex(repository, vector_store, document_id)
    await repository.update_document_status(
        document_id=document_id,
        status=DocumentStatus.FAILED.value,
        error_message=error[:1000],
        stage=stage,
    )
    return StageResult(success=False, error=error)


def _no_text_reason(model: DocumentModel) -> str:
    failed = [page for page in model.pages if page.error]
    if not failed:
        return ERR_NO_CONTENT
    return f"{ERR_NO_CONTENT}: {len(failed)} page(s) need OCR ({failed[0].error})"


class ParseDocument:
    """Stage 1: read the original file into a stored ``DocumentModel``."""

    def __init__(
        self,
        repository: DocumentRepository,
        storage: MinioStorage,
        ocr: PaddleOCR,
        vector_store: QdrantVectorStore,
    ):
        self.repository = repository
        self.storage = storage
        self.ocr = ocr
        self.vector_store = vector_store

    async def execute(self, document_id: UUID, user_id: UUID) -> StageResult:
        document = await _active_document(self.repository, document_id, user_id)
        if document is None:
            return _CANCELLED
        await self.repository.update_document_status(
            document_id=document_id, status=DocumentStatus.PROCESSING.value, stage="parsing"
        )
        try:
            model = await self._parse(document_id, document.storage_path, document.file_type)
            if not model.has_text:
                return await self._fail(
                    document_id,
                    _no_text_reason(model),
                    stage="ocr" if model.ocr_page_count else None,
                )
            await self.storage.upload(
                model_key(document.storage_path), model.to_json(), content_type="application/json"
            )
            await self.repository.record_parse_result(
                document_id, model.page_count, model.ocr_page_count, model.version
            )
            if document.legal is None:  # an attachment is ready once it can be read
                await self.repository.update_document_status(
                    document_id=document_id, status=DocumentStatus.COMPLETED.value
                )
        except Exception as exc:
            logger.exception("Parsing failed for document %s", document_id)
            return await self._fail(document_id, f"Parsing failed: {exc}")
        logger.info(
            "Parsed document %s: pages=%d ocr_pages=%d blocks=%d",
            document_id,
            model.page_count,
            model.ocr_page_count,
            len(model.blocks),
        )
        return StageResult(success=True, needs_index=document.legal is not None)

    async def _fail(
        self, document_id: UUID, error: str, *, stage: str | None = None
    ) -> StageResult:
        return await _fail(self.repository, self.vector_store, document_id, error, stage=stage)

    async def _parse(self, document_id: UUID, storage_path: str, file_type: str) -> DocumentModel:
        async def mark_ocr() -> None:
            await self.repository.update_document_status(
                document_id=document_id, status=DocumentStatus.PROCESSING.value, stage="ocr"
            )

        data = await self.storage.download(storage_path)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / f"source.{file_type}"
            path.write_bytes(data)
            return await parse_file(str(path), file_type.lower(), self.ocr, on_ocr=mark_ocr)


def legal_title(legal: dict) -> str:
    """``45/2019/QH14 Bộ luật Lao động``: what a reader and the embedding see as the document."""
    return " ".join(part for part in (legal.get("number"), legal.get("title")) if part)


def in_force(legal: dict) -> bool:
    """Only a document that vbpl.vn (or the admin) marks HHL is out of force entirely."""
    return legal.get("status") != "HHL"


def validity_payload(legal: dict) -> dict:
    """Payload fields that change with the document's validity, without re-indexing."""
    return {"in_force": in_force(legal), "status_name": legal.get("status_name") or ""}


def _point(
    chunk: Chunk, point_id: str, dense: list[float], document, user_id: UUID
) -> VectorDocument:
    payload = {
        "document_id": str(document.id),
        "user_id": str(user_id),
        "filename": document.filename,
        "chunk_index": chunk.index,
        "section": chunk.section,
        "page_start": chunk.page_start,
        "page_end": chunk.page_end,
        "heading_path": chunk.heading_path,
        "boxes": chunk.boxes,
    }
    if document.legal is not None:
        legal = document.legal
        payload |= validity_payload(legal) | {
            "legal": True,
            "number": legal.get("number") or "",
            "title": legal.get("title") or "",
            "source_url": legal.get("source_url") or "",
            "provision": getattr(chunk, "provision", ""),
        }
    return VectorDocument(
        id=point_id,
        text=chunk.text,
        dense=dense,
        sparse=encode_document(chunk.embedding_text),
        payload=payload,
    )


class IndexDocument:
    """Stage 2: chunk the stored model, embed the chunks and write vectors and rows."""

    def __init__(
        self,
        repository: DocumentRepository,
        storage: MinioStorage,
        embedding: TEIEmbedding,
        vector_store: QdrantVectorStore,
        max_tokens: int,
        embedding_model: str,
    ):
        self.repository = repository
        self.storage = storage
        self.embedding = embedding
        self.vector_store = vector_store
        self.max_tokens = max_tokens
        self.embedding_model = embedding_model

    async def execute(self, document_id: UUID, user_id: UUID) -> StageResult:
        document = await _active_document(self.repository, document_id, user_id)
        if document is None:
            return _CANCELLED
        await self.repository.update_document_status(
            document_id=document_id, status=DocumentStatus.PROCESSING.value, stage="indexing"
        )
        try:
            model = DocumentModel.from_json(
                await self.storage.download(model_key(document.storage_path))
            )
            chunks = await self._chunks(document, model)
            if not chunks:
                return await self._fail(document_id, ERR_NO_CHUNKS)
            rows = await self._write_vectors(document, user_id, chunks)
            if await _active_document(self.repository, document_id, user_id) is None:
                await _unindex(self.repository, self.vector_store, document_id)
                return _CANCELLED
            await self.repository.replace_chunks(document_id, rows)
            await self.repository.update_document_status(
                document_id=document_id,
                status=DocumentStatus.COMPLETED.value,
                chunk_count=len(rows),
            )
        except Exception as exc:
            logger.exception("Indexing failed for document %s", document_id)
            return await self._fail(document_id, f"Indexing failed: {exc}")
        logger.info("Indexed document %s: chunks=%d", document_id, len(rows))
        return StageResult(success=True, chunk_count=len(rows))

    async def _chunks(self, document, model: DocumentModel) -> list[Chunk]:
        if document.legal is None:
            return chunk_document(model, title=document.filename, max_tokens=self.max_tokens)
        chunks, warnings = legal_chunks(model, legal_title(document.legal), self.max_tokens)
        await self.repository.update_legal(document.id, {"parser_warnings": warnings})
        return list(chunks)

    async def _write_vectors(self, document, user_id: UUID, chunks: list[Chunk]) -> list[dict]:
        vectors = await self.embedding.embed_batch([chunk.embedding_text for chunk in chunks])
        rows, points = [], []
        for chunk, vector in zip(chunks, vectors, strict=True):
            point_id = str(uuid.uuid5(document.id, f"chunk-{chunk.index}"))
            rows.append(self._row(chunk, point_id))
            points.append(_point(chunk, point_id, vector, document, user_id))
        await self.vector_store.delete_document(document.id)
        await self.vector_store.upsert(points)
        return rows

    def _row(self, chunk: Chunk, point_id: str) -> dict:
        return {
            "index": chunk.index,
            "content": chunk.text,
            "section": chunk.section,
            "page_start": chunk.page_start,
            "page_end": chunk.page_end,
            "token_count": chunk.token_count,
            "metadata": {
                "heading_path": chunk.heading_path,
                "boxes": chunk.boxes,
                **({"provision": chunk.provision} if getattr(chunk, "provision", "") else {}),
            },
            "embedding_model": self.embedding_model,
            "qdrant_point_id": point_id,
        }

    async def _fail(self, document_id: UUID, error: str) -> StageResult:
        return await _fail(self.repository, self.vector_store, document_id, error)
