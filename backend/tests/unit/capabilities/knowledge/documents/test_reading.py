from uuid import uuid4

import pytest

from kira.assistant.sources import SourceRange
from kira.capabilities.knowledge.documents.ingestion.model import (
    Block,
    BlockKind,
    DocumentModel,
    Page,
)
from kira.capabilities.knowledge.documents.reading import (
    PinnedReadings,
    ReadUnavailableError,
    StoredReading,
)
from kira.db.models import Document


def _model() -> DocumentModel:
    return DocumentModel(
        "fixture",
        True,
        [Page(1, 500, 700), Page(2, 500, 700, ocr_used=True, error="OCR failed")],
        [
            Block("p1-h", 1, BlockKind.HEADER, "Header"),
            Block("p1-b1", 1, BlockKind.PARAGRAPH, "Nộp đề nghị."),
        ],
    )


async def test_a_turn_reads_every_range_from_one_snapshot() -> None:
    document = Document(id=uuid4(), filename="Quy trình.pdf")
    loads = []

    async def load(item: Document) -> StoredReading:
        loads.append(item.id)
        return StoredReading("a" * 64, _model())

    readings = PinnedReadings(load)
    whole = await readings.read(document, None)
    first = await readings.read(document, SourceRange(unit="page", start=1, end=1))

    assert loads == [document.id]
    assert whole.digest == first.digest == "a" * 64
    assert whole.range == SourceRange(unit="page", start=1, end=2)
    assert [entry.block_id for entry in whole.entries] == ["p1-b1"]
    assert whole.gaps == [2] and first.gaps == []


async def test_a_missing_or_empty_snapshot_is_a_clarification() -> None:
    async def missing(_item: Document) -> StoredReading:
        raise FileNotFoundError

    async def empty(_item: Document) -> StoredReading:
        return StoredReading("b" * 64, DocumentModel("fixture", True, [], []))

    document = Document(id=uuid4(), filename="Trống.pdf")
    with pytest.raises(ReadUnavailableError, match="không khả dụng"):
        await PinnedReadings(missing).read(document, None)
    with pytest.raises(ReadUnavailableError, match="không có nội dung"):
        await PinnedReadings(empty).read(document, None)
