"""Document API endpoints - CRUD and processing."""

import io
import uuid
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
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
    document_repository,
    get_storage,
    upload_document_service,
)
from kira.documents.processing.constants import SUPPORTED_TYPES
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


def _enqueue_document_processing(
    document_id: uuid.UUID,
    user_id: uuid.UUID,
    storage_path: str,
) -> str:
    """Enqueue document processing without importing Celery at app startup."""
    from kira.documents.tasks import process_document_task

    task = process_document_task.delay(str(document_id), str(user_id), storage_path)
    return str(task.id)


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile | None = File(None),
    files: list[UploadFile] | None = File(None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
    _: None = Depends(limit_document_upload),
) -> Any:
    """Upload one or more documents and start processing.

    If 'file' is provided (single upload), returns a single document object.
    If 'files' is provided (multiple upload), returns a list of document objects.
    """
    if not file and not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No files uploaded",
        )

    # Process single file first if it's the only one provided (for backward compatibility)
    if file and not files:
        file_ext = _get_file_extension(file.filename or "")
        content = await _read_bounded_upload(file)
        upload_result = await upload_document_service(db).execute(
            UploadDocumentRequest(
                file_name=file.filename or "",
                user_id=current_user.id,
                file_type=file_ext,
                file_content=content,
                file_size=len(content),
                content_type=file.content_type,
            )
        )

        if upload_result.status != "success" or upload_result.document is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=upload_result.message,
            )

        try:
            task_id = _enqueue_document_processing(
                upload_result.document_id,
                current_user.id,
                upload_result.storage_path or "",
            )
            await document_repository(db).update_document_processing_task(
                document_id=upload_result.document_id,
                task_id=task_id,
            )
        except Exception as exc:
            logger.exception(
                "Failed to enqueue document processing for {}", upload_result.document_id
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Failed to enqueue document processing task",
            ) from exc

        serialized = _serialize_document(upload_result.document)
        serialized["processing_task_id"] = task_id
        return serialized

    # Process multiple files (either files is present, or both file and files are present)
    all_files = []
    if file:
        all_files.append(file)
    if files:
        all_files.extend(files)
    if len(all_files) > MAX_UPLOAD_FILES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Too many files; maximum is 10",
        )

    for f in all_files:
        _get_file_extension(f.filename or "")

    results = []
    for f in all_files:
        content = await _read_bounded_upload(f)
        file_ext = _get_file_extension(f.filename or "")
        upload_result = await upload_document_service(db).execute(
            UploadDocumentRequest(
                file_name=f.filename or "",
                user_id=current_user.id,
                file_type=file_ext,
                file_content=content,
                file_size=len(content),
                content_type=f.content_type,
            )
        )

        if upload_result.status != "success" or upload_result.document is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=upload_result.message or f"Failed to upload {f.filename}",
            )

        try:
            task_id = _enqueue_document_processing(
                upload_result.document_id,
                current_user.id,
                upload_result.storage_path or "",
            )
            await document_repository(db).update_document_processing_task(
                document_id=upload_result.document_id,
                task_id=task_id,
            )
        except Exception as exc:
            logger.exception(
                "Failed to enqueue document processing for {}", upload_result.document_id
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Failed to enqueue document processing task",
            ) from exc

        serialized = _serialize_document(upload_result.document)
        serialized["processing_task_id"] = task_id
        results.append(serialized)

    return results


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
        "chunk_count": doc.chunk_count,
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

    return {
        "id": str(doc.id),
        "filename": doc.filename,
        "file_type": doc.file_type,
        "file_size": doc.file_size,
        "status": doc.status,
        "chunk_count": doc.chunk_count,
        "error_message": doc.error_message,
        "created_at": doc.created_at.isoformat(),
        "updated_at": doc.updated_at.isoformat(),
        "processing_task_id": getattr(doc, "processing_task_id", None),
    }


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
    """Manually trigger document processing."""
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

    if doc.status == DocumentStatus.COMPLETED.value:
        return {"message": "Document already processed"}

    try:
        task_id = _enqueue_document_processing(doc.id, current_user.id, doc.storage_path)
        await document_repository(db).update_document_processing_task(
            document_id=doc.id,
            task_id=task_id,
        )
    except Exception as exc:
        logger.exception("Failed to enqueue document processing for {}", doc.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to enqueue document processing task",
        ) from exc

    return {"message": "Processing triggered", "processing_task_id": task_id}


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
            "metadata": chunk.meta_data,
        }
        for chunk in result.chunks
    ]
