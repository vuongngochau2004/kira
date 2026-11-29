"""A document reprocessed successfully must not keep the previous run's error_message."""

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from kira.capabilities.knowledge.documents.repository import DocumentRepository


async def _update_params(**kwargs) -> dict:
    session = AsyncMock()
    session.execute.return_value = MagicMock()
    await DocumentRepository(session).update_document_status(document_id=uuid.uuid4(), **kwargs)
    statement = session.execute.await_args.args[0]
    return statement.compile().params


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["completed", "processing"])
async def test_non_failed_status_clears_error_message(status: str) -> None:
    params = await _update_params(status=status, chunk_count=19)

    assert "error_message" in params
    assert params["error_message"] is None


@pytest.mark.asyncio
async def test_failed_status_stores_error_message() -> None:
    params = await _update_params(status="failed", error_message="Processing failed: ReadTimeout")

    assert params["error_message"] == "Processing failed: ReadTimeout"


@pytest.mark.asyncio
async def test_failed_status_without_message_keeps_existing_error() -> None:
    params = await _update_params(status="failed")

    assert "error_message" not in params


@pytest.mark.asyncio
async def test_processing_status_records_the_stage() -> None:
    params = await _update_params(status="processing", stage="indexing")

    assert params["stage"] == "indexing"


@pytest.mark.asyncio
async def test_replace_chunks_persists_chunk_metadata_and_pages() -> None:
    """Regression: chunk metadata used to be passed as `metadata=` and was never stored."""
    session = AsyncMock()
    session.add_all = MagicMock()
    document_id = uuid.uuid4()

    await DocumentRepository(session).replace_chunks(
        document_id,
        [
            {
                "index": 0,
                "content": "Nội dung",
                "section": 2,
                "page_start": 3,
                "page_end": 4,
                "token_count": 5,
                "metadata": {"heading_path": ["Điều 1"]},
                "qdrant_point_id": "point-0",
            }
        ],
    )

    [row] = list(session.add_all.call_args.args[0])
    assert row.meta_data == {"heading_path": ["Điều 1"]}
    assert (row.section, row.page_start, row.page_end) == (2, 3, 4)
    assert row.qdrant_point_id == "point-0"
    assert session.execute.await_count == 1  # the delete of previous rows
    session.commit.assert_awaited_once()
