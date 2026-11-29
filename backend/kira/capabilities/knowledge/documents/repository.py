"""All SQL for documents and their chunks."""

from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

from kira.capabilities.knowledge.documents.schemas import (
    DocumentConflictError,
    DocumentNotFoundError,
)
from kira.constants import DocumentStatus
from kira.db.models import Document, DocumentChunk, DocumentFolder, utc_now

_BUSY = [DocumentStatus.UPLOADING.value, DocumentStatus.PROCESSING.value]


def _live(document_id: UUID):
    return (Document.id == document_id, Document.deleted_at.is_(None))


class DocumentRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_document(
        self, user_id: UUID, filename: str, file_type: str, file_size: int, storage_path: str
    ) -> Document:
        document = Document(
            user_id=user_id,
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

    async def get_owned_read_sources(self, user_id: UUID, ids: list[UUID]) -> dict[UUID, Document]:
        if not ids:
            return {}
        result = await self.db.execute(
            select(Document)
            .options(noload(Document.chunks))
            .where(
                Document.user_id == user_id,
                Document.id.in_(ids),
                Document.deleted_at.is_(None),
                Document.status != DocumentStatus.CANCELLED.value,
            )
        )
        return {document.id: document for document in result.scalars()}

    async def list_documents(
        self, user_id: UUID, status: str | None = None, limit: int = 100, offset: int = 0
    ) -> tuple[list[Document], int]:
        """A page of the user's documents, newest first, and the total count."""
        filters = [Document.user_id == user_id, Document.deleted_at.is_(None)]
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

    async def list_folders(self, user_id: UUID) -> list[DocumentFolder]:
        rows = await self.db.scalars(
            select(DocumentFolder)
            .where(DocumentFolder.user_id == user_id)
            .order_by(DocumentFolder.name)
        )
        return list(rows)

    async def create_folder(self, user_id: UUID, name: str) -> DocumentFolder:
        folder = await self.db.scalar(
            insert(DocumentFolder)
            .values(user_id=user_id, name=name)
            .on_conflict_do_nothing(index_elements=["user_id", "name"])
            .returning(DocumentFolder)
        )
        if folder is None:
            raise DocumentConflictError("Thư mục có tên này đã tồn tại.")
        await self.db.commit()
        return folder

    async def move_documents(
        self, user_id: UUID, document_ids: set[UUID], folder_id: UUID | None
    ) -> None:
        if (
            folder_id is not None
            and await self.db.scalar(
                select(DocumentFolder.id).where(
                    DocumentFolder.id == folder_id, DocumentFolder.user_id == user_id
                )
            )
            is None
        ):
            raise DocumentNotFoundError
        moved = await self.db.scalars(
            update(Document)
            .where(
                Document.user_id == user_id,
                Document.deleted_at.is_(None),
                Document.id.in_(document_ids),
            )
            .values(folder_id=folder_id, updated_at=Document.updated_at)
            .returning(Document.id)
        )
        if set(moved) != document_ids:
            await self.db.rollback()
            raise DocumentNotFoundError
        await self.db.commit()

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

    async def list_reindexable_documents(
        self, document_id: UUID | None = None
    ) -> list[tuple[UUID, UUID]]:
        """(document id, owner id) of parsed documents that finished, successfully or not."""
        query = select(Document.id, Document.user_id).where(
            Document.parser_version.is_not(None),
            Document.status.in_([DocumentStatus.COMPLETED.value, DocumentStatus.FAILED.value]),
            Document.deleted_at.is_(None),
        )
        if document_id is not None:
            query = query.where(Document.id == document_id)
        result = await self.db.execute(query.order_by(Document.created_at))
        return [(row[0], row[1]) for row in result.all()]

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

    async def get_document_chunks(self, document_id: UUID) -> list[DocumentChunk]:
        result = await self.db.execute(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index)
        )
        return list(result.scalars().all())
