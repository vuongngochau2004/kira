"""Chat attachment endpoints: upload, inspect, reprocess, cancel, delete, pages and the original file."""

import urllib.parse
import uuid
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from kira.auth.dependencies import get_current_user
from kira.auth.rate_limit import limit_user_requests
from kira.capabilities.knowledge.documents.ingestion.parse import SUPPORTED_TYPES
from kira.capabilities.knowledge.documents.schemas import (
    DocumentConflictError,
    DocumentNotFoundError,
    PageNotAvailableError,
)
from kira.constants import ERR_DOC_NOT_FOUND, DocumentStatus
from kira.db.models import Document, User
from kira.db.session import get_session
from kira.deps import (
    cancel_document_service,
    delete_document_service,
    document_pages_service,
    document_repository,
    upload_document_service,
)

router = APIRouter()
MAX_UPLOAD_FILE_BYTES = 20 * 1024 * 1024
MAX_UPLOAD_FILES = 10
UPLOAD_READ_CHUNK_BYTES = 1024 * 1024
limit_document_upload = limit_user_requests("document-upload", maximum=20, window_seconds=3600)


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERR_DOC_NOT_FOUND)


def _serialize_document(doc: Document) -> dict:
    return {
        "id": str(doc.id),
        "filename": doc.filename,
        "conversation_id": str(doc.conversation_id) if doc.conversation_id else None,
        "file_type": doc.file_type,
        "file_size": doc.file_size,
        "status": doc.status,
        "stage": doc.stage,
        "chunk_count": doc.chunk_count,
        "page_count": doc.page_count,
        "ocr_page_count": doc.ocr_page_count,
        "error_message": doc.error_message,
        "created_at": doc.created_at.isoformat(),
        "updated_at": doc.updated_at.isoformat(),
        "processing_task_id": doc.processing_task_id,
    }


# ----- Queueing -----------------------------------------------------------------------------


def _enqueue_parse(document_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """Parse, then index. Celery is imported lazily so the API starts without it."""
    from kira.capabilities.knowledge.documents.tasks import parse_document_task

    return str(parse_document_task.delay(str(document_id), str(user_id)).id)


async def _enqueue_or_503(
    enqueue: Callable[[uuid.UUID, uuid.UUID], str],
    document_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> str:
    """Queue a task and record its id. A broker failure fails the document and becomes 503."""
    repository = document_repository(db)
    try:
        task_id = enqueue(document_id, user_id)
        await repository.update_document_processing_task(document_id, task_id)
    except Exception as exc:
        logger.exception("Failed to enqueue a task for document {}", document_id)
        await repository.update_document_status(
            document_id, DocumentStatus.FAILED.value, error_message="Could not queue processing"
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to enqueue document processing task",
        ) from exc
    return task_id


async def _restart(
    document_id: uuid.UUID,
    user: User,
    db: AsyncSession,
    stage: str,
    enqueue: Callable[[uuid.UUID, uuid.UUID], str],
) -> str:
    """Run a stage again: 404 for a missing document, 409 when it is busy or cannot run it."""
    repository = document_repository(db)
    document = await repository.get_document(document_id, user.id)
    if document is None:
        raise _not_found()
    if not await repository.claim_for_processing(document_id, user.id, stage):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document is being processed or was cancelled",
        )
    return await _enqueue_or_503(enqueue, document_id, user.id, db)


# ----- Upload -------------------------------------------------------------------------------


async def _read_bounded_upload(file: UploadFile) -> bytes:
    """Read an upload while enforcing the file-size limit."""
    chunks: list[bytes] = []
    total_bytes = 0
    while chunk := await file.read(UPLOAD_READ_CHUNK_BYTES):
        total_bytes += len(chunk)
        if total_bytes > MAX_UPLOAD_FILE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="File exceeds the 20 MiB upload limit",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _file_type(filename: str) -> str:
    """The lower-case extension, rejecting types the ingestion pipeline cannot read."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in SUPPORTED_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported file type; allowed: {', '.join(sorted(SUPPORTED_TYPES))}",
        )
    return extension


async def _store_and_enqueue(
    upload: UploadFile, user_id: uuid.UUID, db: AsyncSession, conversation_id: uuid.UUID | None
) -> dict:
    filename = upload.filename or ""
    content = await _read_bounded_upload(upload)
    document = await upload_document_service(db).execute(
        user_id=user_id,
        filename=filename,
        file_type=_file_type(filename),
        content=content,
        content_type=upload.content_type or "application/octet-stream",
        conversation_id=conversation_id,
    )
    task_id = await _enqueue_or_503(_enqueue_parse, document.id, user_id, db)
    return _serialize_document(document) | {"processing_task_id": task_id}


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile | None = File(None),
    files: list[UploadFile] | None = File(None),
    conversation_id: uuid.UUID | None = Form(None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
    _: None = Depends(limit_document_upload),
) -> Any:
    """Upload documents and queue their ingestion.

    ``file`` alone returns one document object; ``files`` (with or without ``file``) returns a list.
    With ``conversation_id`` the files are attachments of that conversation: parsed, never indexed.
    """
    uploads = ([file] if file else []) + (files or [])
    if not uploads:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No files uploaded")
    if len(uploads) > MAX_UPLOAD_FILES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="Too many files; maximum is 10"
        )
    for upload in uploads:
        _file_type(upload.filename or "")  # reject the batch before storing anything
    if conversation_id and not await document_repository(db).owns_conversation(
        current_user.id, conversation_id
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    results = [
        await _store_and_enqueue(upload, current_user.id, db, conversation_id) for upload in uploads
    ]
    return results[0] if file and not files else results


# ----- Reading ------------------------------------------------------------------------------


@router.get("/{document_id}")
async def get_document_info(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> dict:
    document = await document_repository(db).get_document(document_id, current_user.id)
    if document is None:
        raise _not_found()
    return _serialize_document(document)


@router.get("/{document_id}/pages")
async def list_document_pages(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> dict:
    """Pages of a parsed document: size, whether OCR was used, its confidence and errors."""
    try:
        pages = await document_pages_service(db).list(document_id, current_user.id)
    except DocumentNotFoundError as exc:
        raise _not_found() from exc
    return {"pages": pages}


@router.get("/{document_id}/pages/{page}/image")
async def get_document_page_image(
    document_id: uuid.UUID,
    page: int,
    zoom: float = Query(default=1.5, ge=0.5, le=3.0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> Response:
    """PNG of one PDF page; a bbox in PDF points times ``zoom`` is its position in pixels."""
    try:
        image = await document_pages_service(db).render(document_id, current_user.id, page, zoom)
    except (DocumentNotFoundError, PageNotAvailableError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page not found") from exc
    return Response(
        content=image, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"}
    )


@router.get("/{document_id}/text")
async def get_document_text(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> dict:
    """The parsed document as Markdown; 409 while it is still being read."""
    try:
        markdown = await document_pages_service(db).text(document_id, current_user.id)
    except DocumentNotFoundError as exc:
        raise _not_found() from exc
    except PageNotAvailableError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Tài liệu đang được đọc.") from exc
    return {"markdown": markdown}


@router.get("/{document_id}/download")
async def download_document_file(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> Response:
    """The original file, shown inline by the browser."""
    try:
        stored = await document_pages_service(db).original(document_id, current_user.id)
    except DocumentNotFoundError as exc:
        raise _not_found() from exc
    # RFC 6266: Vietnamese file names do not fit a latin-1 header, so send them percent-encoded.
    filename = urllib.parse.quote(stored.filename)
    return Response(
        content=stored.data,
        media_type=stored.media_type,
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{filename}",
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


# ----- Changing -----------------------------------------------------------------------------


@router.post("/{document_id}/process")
async def trigger_processing(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> dict:
    """Parse the document again (e.g. after OCR became available)."""
    task_id = await _restart(document_id, current_user, db, "parsing", _enqueue_parse)
    return {"message": "Processing triggered", "processing_task_id": task_id}


@router.post("/{document_id}/cancel")
async def cancel_user_document(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> dict:
    """Stop processing a document and remove what was stored for it so far."""
    try:
        report = await cancel_document_service(db).execute(document_id, current_user.id)
    except DocumentNotFoundError as exc:
        raise _not_found() from exc
    except DocumentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {
        "document_id": str(document_id),
        "success": True,
        "status": DocumentStatus.CANCELLED.value,
        "message": "Document cancelled",
        "cleanup_errors": report.errors or None,
    }


@router.delete("/{document_id}")
async def delete_user_document(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> dict:
    try:
        await delete_document_service(db).execute(document_id, current_user.id)
    except DocumentNotFoundError as exc:
        raise _not_found() from exc
    return {"message": "Document deleted"}
