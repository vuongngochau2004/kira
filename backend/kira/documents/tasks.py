"""Celery tasks: ``documents.parse`` then ``documents.index`` for each uploaded document."""

import logging
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from kira.core.event_loop import get_worker_event_loop
from kira.db.session import async_session_factory
from kira.deps import index_document_service, parse_document_service
from kira.documents.ingest import StageResult
from kira.worker import celery_app

logger = logging.getLogger(__name__)

_RETRY = {
    "bind": True,
    "autoretry_for": (ConnectionError, TimeoutError),
    "retry_backoff": True,
    "retry_jitter": True,
    "retry_kwargs": {"max_retries": 3},
}


def _run(
    stage: Callable[[AsyncSession], Awaitable[StageResult]],
) -> StageResult:
    async def run() -> StageResult:
        async with async_session_factory() as session:
            return await stage(session)

    return get_worker_event_loop().run_until_complete(run())


def _as_dict(result: StageResult) -> dict:
    return {
        "success": result.success,
        "error": result.error,
        "cancelled": result.cancelled,
        "chunk_count": result.chunk_count,
    }


@celery_app.task(name="documents.parse", **_RETRY)
def parse_document_task(self, document_id: str, user_id: str) -> dict:
    """Parse the uploaded file, then queue indexing."""
    ids = uuid.UUID(document_id), uuid.UUID(user_id)
    result = _run(lambda session: parse_document_service(session).execute(*ids))
    logger.info("documents.parse %s task=%s result=%s", document_id, self.request.id, result)
    if result.success:
        index_document_task.delay(document_id, user_id)
    return _as_dict(result)


@celery_app.task(name="documents.index", **_RETRY)
def index_document_task(self, document_id: str, user_id: str) -> dict:
    """Chunk and embed the parsed document."""
    ids = uuid.UUID(document_id), uuid.UUID(user_id)
    result = _run(lambda session: index_document_service(session).execute(*ids))
    logger.info("documents.index %s task=%s result=%s", document_id, self.request.id, result)
    return _as_dict(result)
