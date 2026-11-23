"""All SQL for documents and chunks: module functions plus the session-bound DocumentRepository."""

import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


async def _get_session(db: AsyncSession | None) -> AsyncSession:
    """Get database session, create new one if not provided."""
    if db is None:
        from kira.db.session import async_session_factory

        return async_session_factory()
    return db


async def create_document(
    user_id: UUID,
    filename: str,
    file_type: str,
    file_size: int,
    storage_path: str,
    db: AsyncSession | None = None,
) -> Any:
    """Create a new document record.

    Args:
        user_id: User ID
        filename: Document filename
        file_type: File extension/type
        file_size: File size in bytes
        storage_path: Storage path (MinIO)
        db: Optional database session

    Returns:
        Document model instance
    """
    from kira.db.models import Document

    session = await _get_session(db)
    doc = Document(
        user_id=user_id,
        filename=filename,
        file_type=file_type,
        file_size=file_size,
        storage_path=storage_path,
        status="uploading",
    )
    session.add(doc)
    await session.commit()
    await session.refresh(doc)
    return doc


async def update_document_status(
    document_id: UUID,
    status: str,
    error_message: str | None = None,
    chunk_count: int = 0,
    stage: str | None = None,
    db: AsyncSession | None = None,
) -> Any | None:
    """Update document processing status.

    Args:
        document_id: Document ID
        status: New status (processing, completed, failed)
        error_message: Optional error message
        chunk_count: Number of chunks created
        stage: Processing stage while status is processing (parsing, indexing), else None
        db: Optional database session

    Returns:
        Updated document or None
    """
    from kira.db.models import Document

    session = await _get_session(db)
    values = {"status": status, "stage": stage, "updated_at": datetime.utcnow()}

    if error_message is not None:
        values["error_message"] = error_message
    elif status != "failed":
        # A reprocessed document leaving the failed state must not keep the old run's error.
        values["error_message"] = None
    if chunk_count > 0:
        values["chunk_count"] = chunk_count

    result = await session.execute(
        update(Document)
        .where(Document.id == document_id)
        .where(Document.deleted_at.is_(None))
        .where(Document.status != "cancelled")
        .values(**values)
        .returning(Document)
    )
    await session.commit()
    return result.scalar_one_or_none()


async def update_document_processing_task(
    document_id: UUID,
    task_id: str | None,
    db: AsyncSession | None = None,
) -> Any | None:
    """Store the Celery task ID used to process a document."""
    from kira.db.models import Document

    session = await _get_session(db)
    result = await session.execute(
        update(Document)
        .where(Document.id == document_id)
        .where(Document.deleted_at.is_(None))
        .values(processing_task_id=task_id, updated_at=datetime.utcnow())
        .returning(Document)
    )
    await session.commit()
    return result.scalar_one_or_none()


async def cancel_document(
    document_id: UUID,
    user_id: UUID,
    reason: str | None = None,
    db: AsyncSession | None = None,
) -> Any | None:
    """Mark an in-progress document as cancelled."""
    from kira.db.models import Document

    session = await _get_session(db)
    result = await session.execute(
        update(Document)
        .where(Document.id == document_id)
        .where(Document.user_id == user_id)
        .where(Document.deleted_at.is_(None))
        .where(Document.status.in_(["uploading", "processing", "failed"]))
        .values(
            status="cancelled",
            error_message=reason or "Processing cancelled by user",
            updated_at=datetime.utcnow(),
        )
        .returning(Document)
    )
    await session.commit()
    return result.scalar_one_or_none()


async def get_document(
    document_id: UUID,
    user_id: UUID | None = None,
    db: AsyncSession | None = None,
) -> Any | None:
    """Get a document by ID.

    Args:
        document_id: Document ID
        user_id: Optional user ID filter
        db: Optional database session

    Returns:
        Document or None
    """
    from kira.db.models import Document

    session = await _get_session(db)
    query = select(Document).where(
        Document.id == document_id,
        Document.deleted_at.is_(None),
    )

    if user_id is not None:
        query = query.where(Document.user_id == user_id)

    result = await session.execute(query)
    return result.scalar_one_or_none()


async def list_documents(
    user_id: UUID,
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession | None = None,
) -> tuple[list[Any], int]:
    """List user's documents.

    Args:
        user_id: User ID
        status: Optional status filter
        limit: Max results
        offset: Pagination offset
        db: Optional database session

    Returns:
        Tuple of (documents list, total count)
    """
    from kira.db.models import Document

    session = await _get_session(db)

    count_query = (
        select(func.count())
        .select_from(Document)
        .where(
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
        )
    )
    if status is not None:
        count_query = count_query.where(Document.status == status)

    total_result = await session.execute(count_query)
    total = total_result.scalar_one()

    query = (
        select(Document)
        .where(Document.user_id == user_id, Document.deleted_at.is_(None))
        .order_by(Document.created_at.desc())
        .limit(limit)
        .offset(offset)
    )

    if status is not None:
        query = query.where(Document.status == status)

    result = await session.execute(query)
    documents = result.scalars().all()

    return list(documents), total


async def delete_document(
    document_id: UUID,
    user_id: UUID,
    db: AsyncSession | None = None,
) -> bool:
    """Soft delete a document.

    Args:
        document_id: Document ID
        user_id: User ID
        db: Optional database session

    Returns:
        True if deleted, False otherwise
    """
    from kira.db.models import Document

    session = await _get_session(db)
    result = await session.execute(
        update(Document)
        .where(Document.id == document_id)
        .where(Document.user_id == user_id)
        .where(Document.deleted_at.is_(None))
        .values(deleted_at=datetime.utcnow())
        .returning(Document)
    )
    await session.commit()
    return result.scalar_one_or_none() is not None


async def list_reindexable_documents(
    db: AsyncSession, document_id: UUID | None = None
) -> list[tuple[UUID, UUID]]:
    """(document id, owner id) of parsed documents that finished, successfully or not."""
    from kira.constants import DocumentStatus
    from kira.db.models import Document

    query = select(Document.id, Document.user_id).where(
        Document.parser_version.is_not(None),
        Document.status.in_([DocumentStatus.COMPLETED.value, DocumentStatus.FAILED.value]),
        Document.deleted_at.is_(None),
    )
    if document_id is not None:
        query = query.where(Document.id == document_id)
    result = await db.execute(query.order_by(Document.created_at))
    return [(row[0], row[1]) for row in result.all()]


async def record_parse_result(
    document_id: UUID,
    page_count: int,
    ocr_page_count: int,
    parser_version: int,
    db: AsyncSession,
) -> None:
    """Store page statistics of a parsed document and move it to the indexing stage."""
    from kira.db.models import Document

    await db.execute(
        update(Document)
        .where(Document.id == document_id, Document.deleted_at.is_(None))
        .values(
            stage="indexing",
            page_count=page_count,
            ocr_page_count=ocr_page_count,
            parser_version=parser_version,
            updated_at=datetime.utcnow(),
        )
    )
    await db.commit()


async def replace_chunks(document_id: UUID, chunks: list[dict], db: AsyncSession) -> None:
    """Replace every chunk row of a document (re-indexing is idempotent)."""
    from kira.db.models import DocumentChunk

    await db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
    db.add_all(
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
    await db.commit()


async def get_document_chunks(
    document_id: UUID,
    db: AsyncSession | None = None,
) -> list[Any]:
    """Get all chunks for a document.

    Args:
        document_id: Document ID
        db: Optional database session

    Returns:
        List of chunks
    """
    from kira.db.models import DocumentChunk

    session = await _get_session(db)
    result = await session.execute(
        select(DocumentChunk)
        .where(DocumentChunk.document_id == document_id)
        .order_by(DocumentChunk.chunk_index)
    )
    return list(result.scalars().all())


class DocumentRepository:
    """Adapter that implements document persistence with SQLAlchemy."""

    def __init__(self, db: AsyncSession):
        """Initialize repository with a request/session scoped DB session."""
        self.db = db

    async def create_document(
        self,
        user_id: UUID,
        filename: str,
        file_type: str,
        file_size: int,
        storage_path: str,
    ) -> Any:
        """Create a document metadata record."""
        return await create_document(
            user_id=user_id,
            filename=filename,
            file_type=file_type,
            file_size=file_size,
            storage_path=storage_path,
            db=self.db,
        )

    async def update_document_status(
        self,
        document_id: UUID,
        status: str,
        error_message: str | None = None,
        chunk_count: int = 0,
        stage: str | None = None,
    ) -> Any | None:
        """Update document processing status."""
        return await update_document_status(
            document_id=document_id,
            status=status,
            error_message=error_message,
            chunk_count=chunk_count,
            stage=stage,
            db=self.db,
        )

    async def update_document_processing_task(
        self,
        document_id: UUID,
        task_id: str | None,
    ) -> Any | None:
        """Store or clear the Celery task ID for a document."""
        return await update_document_processing_task(
            document_id=document_id,
            task_id=task_id,
            db=self.db,
        )

    async def cancel_document(
        self,
        document_id: UUID,
        user_id: UUID,
        reason: str | None = None,
    ) -> Any | None:
        """Mark a document as cancelled."""
        return await cancel_document(
            document_id=document_id,
            user_id=user_id,
            reason=reason,
            db=self.db,
        )

    async def get_document(self, document_id: UUID, user_id: UUID | None = None) -> Any | None:
        """Fetch a document by ID, optionally scoped to a user."""
        return await get_document(
            document_id=document_id,
            user_id=user_id,
            db=self.db,
        )

    async def list_documents(
        self,
        user_id: UUID,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[Any], int]:
        """List documents for a user."""
        return await list_documents(
            user_id=user_id,
            status=status,
            limit=limit,
            offset=offset,
            db=self.db,
        )

    async def delete_document(self, document_id: UUID, user_id: UUID) -> bool:
        """Soft-delete a document."""
        return await delete_document(
            document_id=document_id,
            user_id=user_id,
            db=self.db,
        )

    async def list_reindexable_documents(
        self, document_id: UUID | None = None
    ) -> list[tuple[UUID, UUID]]:
        return await list_reindexable_documents(self.db, document_id)

    async def record_parse_result(
        self, document_id: UUID, page_count: int, ocr_page_count: int, parser_version: int
    ) -> None:
        await record_parse_result(document_id, page_count, ocr_page_count, parser_version, self.db)

    async def replace_chunks(self, document_id: UUID, chunks: list[dict]) -> None:
        await replace_chunks(document_id, chunks, self.db)

    async def get_document_chunks(self, document_id: UUID) -> list[Any]:
        """Fetch chunks for a document."""
        return await get_document_chunks(
            document_id=document_id,
            db=self.db,
        )
