"""Document API endpoints - CRUD and processing."""

import io
import uuid
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import Response, StreamingResponse
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from kira.auth.dependencies import get_current_user
from kira.auth.rate_limit import limit_user_requests
from kira.constants import (
    DEFAULT_LIMIT,
    DEFAULT_OFFSET,
    ERR_DOC_NOT_FOUND,
    DocumentStatus,
)
from kira.db.models import User
from kira.db.session import get_session
from kira.deps import (
    cancel_document_service,
    delete_document_service,
    document_pages_service,
    document_repository,
    get_storage,
    upload_document_service,
)
from kira.documents.ingestion.parse import SUPPORTED_TYPES
from kira.documents.pages import DocumentNotFoundError, PageNotAvailableError
from kira.documents.queries import (
    DownloadDocument,
    GetDocument,
    GetDocumentChunks,
    ListDocuments,
)
from kira.documents.schemas import (
    CancelDocumentRequest,
    DeleteDocumentRequest,
    DownloadDocumentRequest,
    GetDocumentChunksRequest,
    GetDocumentRequest,
    ListDocumentsRequest,
    UploadDocumentRequest,
)

router = APIRouter()
MAX_UPLOAD_FILE_BYTES = 20 * 1024 * 1024
MAX_UPLOAD_FILES = 10
UPLOAD_READ_CHUNK_BYTES = 1024 * 1024
limit_document_upload = limit_user_requests("document-upload", maximum=20, window_seconds=3600)


async def _read_bounded_upload(file: UploadFile) -> bytes:
    """Read an upload while enforcing the application file-size limit."""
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


def _enqueue_document_indexing(document_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """Queue only the index stage (chunk + embed) from the stored document model."""
    from kira.documents.tasks import index_document_task

    return str(index_document_task.delay(str(document_id), str(user_id)).id)


def _enqueue_document_processing(document_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """Queue ingestion (parse, then index) without importing Celery at app startup."""
    from kira.documents.tasks import parse_document_task

    task = parse_document_task.delay(str(document_id), str(user_id))
    return str(task.id)


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile | None = File(None),
    files: list[UploadFile] | None = File(None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
    _: None = Depends(limit_document_upload),
) -> Any:
    """Upload documents and queue their ingestion.

    ``file`` alone returns one document object; ``files`` (with or without ``file``) returns a list.
    """
    uploads = ([file] if file else []) + (files or [])
    if not uploads:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No files uploaded")
    if len(uploads) > MAX_UPLOAD_FILES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="Too many files; maximum is 10"
        )
    for upload in uploads:
        _get_file_extension(upload.filename or "")  # reject the batch before storing anything

    results = [await _store_and_enqueue(upload, current_user.id, db) for upload in uploads]
    return results[0] if file and not files else results


async def _store_and_enqueue(upload: UploadFile, user_id: uuid.UUID, db: AsyncSession) -> dict:
    content = await _read_bounded_upload(upload)
    result = await upload_document_service(db).execute(
        UploadDocumentRequest(
            file_name=upload.filename or "",
            user_id=user_id,
            file_type=_get_file_extension(upload.filename or ""),
            file_content=content,
            file_size=len(content),
            content_type=upload.content_type,
        )
    )
    if result.status != "success" or result.document is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=result.message or f"Failed to upload {upload.filename}",
        )
    task_id = await _enqueue_or_503(_enqueue_document_processing, result.document_id, user_id, db)
    serialized = _serialize_document(result.document)
    serialized["processing_task_id"] = task_id
    return serialized


async def _enqueue_or_503(enqueue, document_id: uuid.UUID, user_id: uuid.UUID, db) -> str:
    """Queue a task and record its id; a broker failure becomes 503."""
    try:
        task_id = enqueue(document_id, user_id)
        await document_repository(db).update_document_processing_task(
            document_id=document_id, task_id=task_id
        )
    except Exception as exc:
        logger.exception("Failed to enqueue a task for document {}", document_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to enqueue document processing task",
        ) from exc
    return task_id


def _get_file_extension(filename: str) -> str:
    """Return the lower-case extension, rejecting types the ingestion pipeline cannot read."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in SUPPORTED_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported file type; allowed: {', '.join(sorted(SUPPORTED_TYPES))}",
        )
    return extension


@router.get("")
async def list_user_documents(
    limit: int = DEFAULT_LIMIT,
    offset: int = DEFAULT_OFFSET,
    status_filter: str | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """List user's documents."""
    result = await ListDocuments(repository=document_repository(db)).execute(
        ListDocumentsRequest(
            user_id=current_user.id,
            status=status_filter,
            limit=limit,
            offset=offset,
        )
    )

    return {
        "documents": [_serialize_document(doc) for doc in result.documents],
        "total": result.total,
        "limit": result.limit,
        "offset": result.offset,
    }


def _serialize_document(doc: Any) -> dict:
    """Serialize document to dict."""
    return {
        "id": str(doc.id),
        "filename": doc.filename,
        "file_type": doc.file_type,
        "file_size": doc.file_size,
        "status": doc.status,
        "stage": getattr(doc, "stage", None),
        "chunk_count": doc.chunk_count,
        "page_count": getattr(doc, "page_count", None),
        "ocr_page_count": getattr(doc, "ocr_page_count", None),
        "error_message": getattr(doc, "error_message", None),
        "created_at": doc.created_at.isoformat(),
        "updated_at": doc.updated_at.isoformat(),
        "processing_task_id": getattr(doc, "processing_task_id", None),
    }


@router.get("/{document_id}")
async def get_document_info(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Get document details."""
    result = await GetDocument(repository=document_repository(db)).execute(
        GetDocumentRequest(
            document_id=uuid.UUID(document_id),
            user_id=current_user.id,
        )
    )

    doc = result.document
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERR_DOC_NOT_FOUND,
        )

    return _serialize_document(doc)


@router.post("/{document_id}/cancel")
async def cancel_user_document(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Cancel an uploaded document that is still being processed."""
    result = await cancel_document_service(db).execute(
        CancelDocumentRequest(
            document_id=uuid.UUID(document_id),
            user_id=current_user.id,
        )
    )

    if not result.success:
        if result.message == "Document not found":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=ERR_DOC_NOT_FOUND,
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=result.message,
        )

    return result.to_dict()


@router.delete("/{document_id}")
async def delete_user_document(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Delete a document."""
    result = await delete_document_service(db).execute(
        DeleteDocumentRequest(
            document_id=uuid.UUID(document_id),
            user_id=current_user.id,
        )
    )

    if not result.success:
        if result.message == "Document not found":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=ERR_DOC_NOT_FOUND,
            )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=result.message,
        )

    return {"message": "Document deleted"}


@router.post("/{document_id}/process")
async def trigger_processing(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Parse and index the document again (e.g. after OCR became available)."""
    result = await GetDocument(repository=document_repository(db)).execute(
        GetDocumentRequest(
            document_id=uuid.UUID(document_id),
            user_id=current_user.id,
        )
    )

    doc = result.document
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERR_DOC_NOT_FOUND,
        )

    if doc.status in (DocumentStatus.UPLOADING.value, DocumentStatus.PROCESSING.value):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Document is being processed"
        )

    task_id = await _enqueue_or_503(_enqueue_document_processing, doc.id, current_user.id, db)
    return {"message": "Processing triggered", "processing_task_id": task_id}


@router.post("/{document_id}/reindex")
async def trigger_reindex(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Chunk and embed again from the stored document model, without parsing or OCR."""
    doc = await document_repository(db).get_document(
        document_id=document_id, user_id=current_user.id
    )
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERR_DOC_NOT_FOUND)
    if doc.status in (DocumentStatus.UPLOADING.value, DocumentStatus.PROCESSING.value):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Document is being processed"
        )
    if doc.parser_version is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Document was never parsed"
        )
    task_id = await _enqueue_or_503(_enqueue_document_indexing, doc.id, current_user.id, db)
    return {"message": "Re-indexing triggered", "processing_task_id": task_id}


@router.get("/{document_id}/pages")
async def list_document_pages(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Pages of a parsed document: size, whether OCR was used, its confidence and errors."""
    try:
        pages = await document_pages_service(db).list(document_id, current_user.id)
    except DocumentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=ERR_DOC_NOT_FOUND
        ) from exc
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


@router.get("/{document_id}/download")
async def download_document_file(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Stream an owned file using the shared access-token authentication dependency."""
    download_result = await DownloadDocument(
        repository=document_repository(db),
        storage=get_storage(),
    ).execute(
        DownloadDocumentRequest(
            document_id=uuid.UUID(document_id),
            user_id=current_user.id,
        )
    )

    if not download_result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERR_DOC_NOT_FOUND,
        )

    return StreamingResponse(
        io.BytesIO(download_result.file_bytes),
        media_type=download_result.media_type,
        headers={
            "Content-Disposition": f"inline; filename={download_result.filename}",
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.get("/{document_id}/chunks")
async def get_document_chunks_endpoint(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
):
    """Get all chunks of a document, verifying that the user owns the document."""
    result = await GetDocumentChunks(repository=document_repository(db)).execute(
        GetDocumentChunksRequest(
            document_id=uuid.UUID(document_id),
            user_id=current_user.id,
        )
    )
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERR_DOC_NOT_FOUND,
        )

    return [
        {
            "id": str(chunk.id),
            "chunk_index": chunk.chunk_index,
            "content": chunk.content,
            "section": chunk.section,
            "page_start": chunk.page_start,
            "page_end": chunk.page_end,
            "metadata": chunk.meta_data,
        }
        for chunk in result.chunks
    ]
