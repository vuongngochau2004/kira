"""All SQL for documents and their chunks."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select, type_coerce, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

from kira.constants import DocumentStatus
from kira.db.models import Conversation, Document, DocumentChunk, utc_now

_BUSY = [DocumentStatus.UPLOADING.value, DocumentStatus.PROCESSING.value]


def _live(document_id: UUID):
    return (Document.id == document_id, Document.deleted_at.is_(None))


class DocumentRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_document(
        self,
        user_id: UUID,
        filename: str,
        file_type: str,
        file_size: int,
        storage_path: str,
        conversation_id: UUID | None = None,
        legal: dict | None = None,
    ) -> Document:
        document = Document(
            user_id=user_id,
            conversation_id=conversation_id,
            legal=legal,
            filename=filename,
            file_type=file_type,
            file_size=file_size,
            storage_path=storage_path,
            status=DocumentStatus.UPLOADING.value,
        )
        self.db.add(document)
        await self.db.commit()
        await self.db.refresh(document)
        return document

    async def get_document(self, document_id: UUID, user_id: UUID | None = None) -> Document | None:
        """A live document; with ``user_id``, only when that user owns it."""
        query = select(Document).where(*_live(document_id))
        if user_id is not None:
            query = query.where(Document.user_id == user_id)
        return (await self.db.execute(query)).scalar_one_or_none()

    async def get_owned_read_sources(
        self, user_id: UUID, ids: list[UUID], conversation_id: UUID | None = None
    ) -> dict[UUID, Document]:
        """The user's readable documents; attachments only of ``conversation_id``."""
        if not ids:
            return {}
        attachment = (
            Document.conversation_id.is_(None)
            if conversation_id is None
            else or_(
                Document.conversation_id.is_(None), Document.conversation_id == conversation_id
            )
        )
        result = await self.db.execute(
            select(Document)
            .options(noload(Document.chunks))
            .where(
                Document.user_id == user_id,
                Document.id.in_(ids),
                Document.deleted_at.is_(None),
                Document.status != DocumentStatus.CANCELLED.value,
                attachment,
            )
        )
        return {document.id: document for document in result.scalars()}

    async def owns_conversation(self, user_id: UUID, conversation_id: UUID) -> bool:
        result = await self.db.execute(
            select(Conversation.id).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
                Conversation.deleted_at.is_(None),
            )
        )
        return result.scalar_one_or_none() is not None

    async def bind_attachments(
        self, user_id: UUID, conversation_id: UUID, document_ids: list[UUID]
    ) -> None:
        """Attach the user's unbound uploads to the conversation whose turn first used them."""
        if not document_ids:
            return
        await self.db.execute(
            update(Document)
            .where(
                Document.id.in_(document_ids),
                Document.user_id == user_id,
                Document.conversation_id.is_(None),
            )
            .values(conversation_id=conversation_id, updated_at=utc_now())
        )
        await self.db.commit()

    async def conversation_documents(self, user_id: UUID, conversation_id: UUID) -> list[Document]:
        """Live attachments of one of the user's conversations, oldest first."""
        result = await self.db.execute(
            select(Document)
            .options(noload(Document.chunks))
            .where(
                Document.user_id == user_id,
                Document.conversation_id == conversation_id,
                Document.deleted_at.is_(None),
            )
            .order_by(Document.created_at)
        )
        return list(result.scalars())

    async def list_documents(
        self, user_id: UUID, status: str | None = None, limit: int = 100, offset: int = 0
    ) -> tuple[list[Document], int]:
        """A page of the user's documents, newest first, and the total count."""
        filters = [
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
            Document.conversation_id.is_(None),
        ]
        if status is not None:
            filters.append(Document.status == status)
        total = (
            await self.db.execute(select(func.count()).select_from(Document).where(*filters))
        ).scalar_one()
        rows = await self.db.execute(
            select(Document)
            .where(*filters)
            .order_by(Document.created_at.desc(), Document.id)
            .limit(limit)
            .offset(offset)
        )
        return list(rows.scalars().all()), total

    async def update_document_status(
        self,
        document_id: UUID,
        status: str,
        error_message: str | None = None,
        chunk_count: int = 0,
        stage: str | None = None,
    ) -> Document | None:
        """Move a document to ``status``; a cancelled document stays cancelled."""
        values: dict = {"status": status, "stage": stage, "updated_at": utc_now()}
        if error_message is not None:
            values["error_message"] = error_message
        elif status != DocumentStatus.FAILED.value:
            # A reprocessed document leaving the failed state must not keep the old run's error.
            values["error_message"] = None
        if chunk_count > 0:
            values["chunk_count"] = chunk_count
        result = await self.db.execute(
            update(Document)
            .where(*_live(document_id), Document.status != DocumentStatus.CANCELLED.value)
            .values(**values)
            .returning(Document)
        )
        await self.db.commit()
        return result.scalar_one_or_none()

    async def update_document_processing_task(self, document_id: UUID, task_id: str) -> None:
        """Remember the Celery task processing the document, so it can be revoked."""
        await self.db.execute(
            update(Document)
            .where(*_live(document_id))
            .values(processing_task_id=task_id, updated_at=utc_now())
        )
        await self.db.commit()

    async def claim_for_processing(self, document_id: UUID, user_id: UUID, stage: str) -> bool:
        """Mark an idle document as processing; False when it is busy, cancelled or not the user's.

        One conditional UPDATE, so two concurrent reprocess requests cannot both start a pipeline.
        """
        result = await self.db.execute(
            update(Document)
            .where(
                *_live(document_id),
                Document.user_id == user_id,
                Document.status.not_in([*_BUSY, DocumentStatus.CANCELLED.value]),
            )
            .values(
                status=DocumentStatus.PROCESSING.value,
                stage=stage,
                updated_at=utc_now(),
                **({"parser_version": None} if stage == "parsing" else {}),
            )
            .returning(Document.id)
        )
        await self.db.commit()
        return result.scalar_one_or_none() is not None

    async def cancel_document(self, document_id: UUID, user_id: UUID, reason: str) -> bool:
        """Mark an unfinished document as cancelled; False when it is not cancellable."""
        result = await self.db.execute(
            update(Document)
            .where(
                *_live(document_id),
                Document.user_id == user_id,
                Document.status.in_([*_BUSY, DocumentStatus.FAILED.value]),
            )
            .values(
                status=DocumentStatus.CANCELLED.value, error_message=reason, updated_at=utc_now()
            )
            .returning(Document.id)
        )
        await self.db.commit()
        return result.scalar_one_or_none() is not None

    async def delete_document(self, document_id: UUID, user_id: UUID) -> bool:
        """Soft delete; False when the user has no such document."""
        result = await self.db.execute(
            update(Document)
            .where(*_live(document_id), Document.user_id == user_id)
            .values(deleted_at=utc_now())
            .returning(Document.id)
        )
        await self.db.commit()
        return result.scalar_one_or_none() is not None

    async def list_library_documents(self, created_before: datetime) -> list[Document]:
        """Live documents of the removed personal library: neither an attachment nor legal."""
        result = await self.db.execute(
            select(Document)
            .options(noload(Document.chunks))
            .where(
                Document.conversation_id.is_(None),
                Document.legal.is_(None),
                Document.deleted_at.is_(None),
                Document.created_at < created_before,
            )
            .order_by(Document.created_at)
        )
        return list(result.scalars())

    async def list_reindexable_documents(
        self, document_id: UUID | None = None
    ) -> list[tuple[UUID, UUID]]:
        """(document id, owner id) of parsed legal documents that finished, successfully or not."""
        query = select(Document.id, Document.user_id).where(
            Document.parser_version.is_not(None),
            Document.status.in_([DocumentStatus.COMPLETED.value, DocumentStatus.FAILED.value]),
            Document.deleted_at.is_(None),
            Document.legal.is_not(None),
        )
        if document_id is not None:
            query = query.where(Document.id == document_id)
        result = await self.db.execute(query.order_by(Document.created_at))
        return [(row[0], row[1]) for row in result.all()]

    async def find_legal(self, vbpl_id: str) -> Document | None:
        """The live corpus document imported from this vbpl.vn id."""
        result = await self.db.execute(
            select(Document).where(
                Document.deleted_at.is_(None), Document.legal["vbpl_id"].astext == vbpl_id
            )
        )
        return result.scalar_one_or_none()

    async def list_legal(self) -> list[Document]:
        """Live documents of the legal corpus, newest first."""
        result = await self.db.execute(
            select(Document)
            .options(noload(Document.chunks))
            .where(Document.deleted_at.is_(None), Document.legal.is_not(None))
            .order_by(Document.created_at.desc(), Document.id)
        )
        return list(result.scalars())

    async def get_legal(self, document_id: UUID) -> Document | None:
        result = await self.db.execute(
            select(Document).where(*_live(document_id), Document.legal.is_not(None))
        )
        return result.scalar_one_or_none()

    async def record_fetch(
        self, document_id: UUID, filename: str, file_size: int, legal: dict
    ) -> None:
        """Store what the vbpl.vn page said; the admin's ``replaced_by`` note is kept."""
        await self.db.execute(
            update(Document)
            .where(*_live(document_id), Document.legal.is_not(None))
            .values(
                filename=filename[:255],
                file_size=file_size,
                legal=Document.legal.op("||")(type_coerce(legal, JSONB)),
                updated_at=utc_now(),
            )
        )
        await self.db.commit()

    async def update_legal(self, document_id: UUID, values: dict) -> dict | None:
        """Merge ``values`` into the document's legal metadata; returns the merged metadata."""
        result = await self.db.execute(
            update(Document)
            .where(*_live(document_id), Document.legal.is_not(None))
            .values(legal=Document.legal.op("||")(type_coerce(values, JSONB)), updated_at=utc_now())
            .returning(Document.legal)
        )
        await self.db.commit()
        return result.scalar_one_or_none()

    async def record_parse_result(
        self, document_id: UUID, page_count: int, ocr_page_count: int, parser_version: int
    ) -> None:
        """Store page statistics of a parsed document and move it to the indexing stage."""
        await self.db.execute(
            update(Document)
            .where(*_live(document_id))
            .values(
                stage="indexing",
                page_count=page_count,
                ocr_page_count=ocr_page_count,
                parser_version=parser_version,
                updated_at=utc_now(),
            )
        )
        await self.db.commit()

    async def replace_chunks(self, document_id: UUID, chunks: list[dict]) -> None:
        """Replace every chunk row of a document (re-indexing is idempotent)."""
        await self.db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
        self.db.add_all(
            DocumentChunk(
                document_id=document_id,
                chunk_index=chunk["index"],
                content=chunk["content"],
                section=chunk["section"],
                page_start=chunk.get("page_start"),
                page_end=chunk.get("page_end"),
                token_count=chunk["token_count"],
                meta_data=chunk.get("metadata", {}),
                embedding_model=chunk.get("embedding_model", ""),
                qdrant_point_id=chunk.get("qdrant_point_id"),
            )
            for chunk in chunks
        )
        await self.db.commit()
