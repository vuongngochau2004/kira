"""Admin endpoints of the shared legal corpus: import vbpl.vn pages, upload files, track, correct."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from kira.auth.dependencies import require_admin
from kira.capabilities.knowledge.documents.ingestion.parse import SUPPORTED_TYPES
from kira.capabilities.knowledge.documents.schemas import DocumentConflictError
from kira.capabilities.knowledge.documents.vbpl import VbplError
from kira.capabilities.knowledge.legal.schemas import (
    ImportRequest,
    LegalDocumentBusyError,
    LegalDocumentNotFoundError,
    UpdateRequest,
    Validity,
)
from kira.constants import DocumentStatus
from kira.db.models import Document, User
from kira.db.session import get_session
from kira.deps import document_repository, legal_corpus_service

router = APIRouter()
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
Stage = Literal["fetching", "parsing"]


def _serialize(document: Document) -> dict:
    return {
        "id": str(document.id),
        "filename": document.filename,
        "file_type": document.file_type,
        "status": document.status,
        "stage": document.stage,
        "error_message": document.error_message,
        "chunk_count": document.chunk_count,
        "page_count": document.page_count,
        "ocr_page_count": document.ocr_page_count,
        "legal": document.legal,
        "created_at": document.created_at.isoformat(),
        "updated_at": document.updated_at.isoformat(),
    }


def _enqueue(stage: Stage, document: Document) -> str:
    """Celery is imported lazily so the API starts without it."""
    from kira.capabilities.knowledge.documents.tasks import fetch_document_task, parse_document_task

    task = fetch_document_task if stage == "fetching" else parse_document_task
    return str(task.delay(str(document.id), str(document.user_id)).id)


async def _queue(stage: Stage, document: Document, db: AsyncSession) -> None:
    """Queue the first stage; a broker failure fails the document and becomes 503."""
    repository = document_repository(db)
    try:
        await repository.update_document_processing_task(document.id, _enqueue(stage, document))
    except Exception as exc:
        logger.exception("Failed to queue {} for legal document {}", stage, document.id)
        await repository.update_document_status(
            document.id, DocumentStatus.FAILED.value, error_message="Could not queue processing"
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Processing queue unavailable"
        ) from exc


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Legal document not found")


@contextmanager
def _service_errors() -> Iterator[None]:
    try:
        yield
    except LegalDocumentNotFoundError as exc:
        raise _not_found() from exc
    except (LegalDocumentBusyError, DocumentConflictError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Document is being processed") from exc


@router.get("")
async def list_legal_documents(
    _: User = Depends(require_admin), db: AsyncSession = Depends(get_session)
) -> list[dict]:
    return [_serialize(document) for document in await legal_corpus_service(db).list()]


@router.post("/import")
async def import_legal_documents(
    body: ImportRequest,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
) -> list[dict]:
    """One result per URL: the queued document, or why that URL was refused."""
    corpus, results = legal_corpus_service(db), list[dict]()
    for url in body.urls:
        try:
            document = await corpus.add_url(url, admin.id)
        except VbplError as exc:
            results.append({"url": url, "error": str(exc)})
            continue
        except LegalDocumentBusyError:
            results.append({"url": url, "error": "Văn bản đang được xử lý."})
            continue
        await _queue("fetching", document, db)
        results.append({"url": url, "document": _serialize(document)})
    return results


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_legal_document(
    file: UploadFile = File(...),
    number: str = Form(..., min_length=1, max_length=100),
    title: str = Form(..., min_length=1, max_length=500),
    doc_type: str | None = Form(None, max_length=100),
    agency: str | None = Form(None, max_length=200),
    issued: str | None = Form(None, max_length=10),
    effective_from: str | None = Form(None, max_length=10),
    validity: Validity = Form("CHL"),
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
) -> dict:
    """A legal document that vbpl.vn cannot serve, with the metadata the admin enters."""
    filename = file.filename or ""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in SUPPORTED_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Unsupported file type")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File exceeds the 20 MiB limit")
    metadata = {
        "number": number.strip(),
        "title": title.strip(),
        "doc_type": doc_type,
        "agency": agency,
        "issued": issued,
        "effective_from": effective_from,
        "status": validity,
    }
    document = await legal_corpus_service(db).add_file(
        admin.id,
        filename,
        extension,
        content,
        file.content_type or "application/octet-stream",
        metadata,
    )
    await _queue("parsing", document, db)
    return _serialize(document)


@router.patch("/{document_id}")
async def update_legal_document(
    document_id: uuid.UUID,
    body: UpdateRequest,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
) -> dict:
    with _service_errors():
        legal = await legal_corpus_service(db).update(document_id, body.status, body.replaced_by)
    return {"id": str(document_id), "legal": legal}


@router.post("/{document_id}/refresh")
async def refresh_legal_document(
    document_id: uuid.UUID,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
) -> dict:
    """Fetch the vbpl.vn page again (or parse an uploaded file again), then re-index."""
    with _service_errors():
        document, stage = await legal_corpus_service(db).refresh(document_id)
    await _queue(stage, document, db)
    return {"id": str(document_id), "stage": stage}


@router.delete("/{document_id}")
async def delete_legal_document(
    document_id: uuid.UUID,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_session),
) -> dict:
    with _service_errors():
        report = await legal_corpus_service(db).delete(document_id)
    return {"id": str(document_id), "cleanup_errors": report.errors}
