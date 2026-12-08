"""Celery tasks: [``documents.fetch``], ``documents.parse``, then ``documents.index`` for legal documents.

Failures are not retried: each stage records why it failed, and the user reprocesses the document.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from kira.capabilities.knowledge.documents.ingest import StageResult
from kira.core.event_loop import get_worker_event_loop
from kira.db.session import async_session_factory
from kira.deps import (
    document_repository,
    fetch_document_service,
    index_document_service,
    parse_document_service,
)
from kira.worker import celery_app

logger = logging.getLogger(__name__)


def _run[T](work: Callable[[AsyncSession], Awaitable[T]]) -> T:
    async def run() -> T:
        async with async_session_factory() as session:
            return await work(session)

    return get_worker_event_loop().run_until_complete(run())


def _as_dict(result: StageResult) -> dict:
    return {
        "success": result.success,
        "error": result.error,
        "cancelled": result.cancelled,
        "chunk_count": result.chunk_count,
    }


@celery_app.task(name="documents.fetch", bind=True)
def fetch_document_task(self, document_id: str, user_id: str) -> dict:
    """Read the vbpl.vn page of a legal document, then queue parsing."""
    ids = uuid.UUID(document_id), uuid.UUID(user_id)
    result = _run(lambda session: fetch_document_service(session).execute(*ids))
    logger.info("documents.fetch %s task=%s result=%s", document_id, self.request.id, result)
    if result.success:
        task_id = str(parse_document_task.delay(document_id, user_id).id)
        _run(
            lambda session: document_repository(session).update_document_processing_task(
                ids[0], task_id
            )
        )
    return _as_dict(result)


@celery_app.task(name="documents.parse", bind=True)
def parse_document_task(self, document_id: str, user_id: str) -> dict:
    """Parse the file into its stored model; then index a legal document, an attachment is ready."""
    ids = uuid.UUID(document_id), uuid.UUID(user_id)
    result = _run(lambda session: parse_document_service(session).execute(*ids))
    logger.info("documents.parse %s task=%s result=%s", document_id, self.request.id, result)
    if result.success and result.needs_index:
        task_id = str(index_document_task.delay(document_id, user_id).id)
        # Recorded so that cancelling during indexing revokes this task, not the finished parse.
        _run(
            lambda session: document_repository(session).update_document_processing_task(
                ids[0], task_id
            )
        )
    return _as_dict(result)


@celery_app.task(name="documents.index", bind=True)
def index_document_task(self, document_id: str, user_id: str) -> dict:
    """Chunk and embed the parsed document."""
    ids = uuid.UUID(document_id), uuid.UUID(user_id)
    result = _run(lambda session: index_document_service(session).execute(*ids))
    logger.info("documents.index %s task=%s result=%s", document_id, self.request.id, result)
    return _as_dict(result)
