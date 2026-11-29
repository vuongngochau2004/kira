"""Synthetic ordered sources and saved parent graphs for the routing evaluator."""

from datetime import UTC, datetime
from uuid import UUID

from kira.assistant.diagrams import DiagramGraph, DiagramReference, SavedDiagram
from kira.assistant.scope import TurnScope
from kira.capabilities.knowledge.documents.ingestion.model import (
    Block,
    BlockKind,
    DocumentModel,
    Page,
)
from kira.capabilities.knowledge.documents.reading import (
    PinnedReadings,
    StoredReading,
    ensure_readable,
)
from kira.db.models import Document

SOURCE_ID = UUID("4d2fd8d0-d4eb-44c5-9950-f708c038cce4")
ALTERNATE_ID = UUID("89f8d5bc-34df-4075-818c-1b241ed78044")
PARENT_ID = UUID("83985b64-ddb5-4b6d-a23d-4f689952e75f")
PARENT_MESSAGE = UUID("718a096d-eeef-43b5-95bc-b49fe26c0b5e")

BAKE = "Nướng đến khi chín"
DECORATE = "Trang trí bánh"


def _baking_graph() -> DiagramGraph:
    return DiagramGraph.model_validate(
        {
            "title": "Làm bánh",
            "nodes": [
                {"id": "bake", "kind": "step", "label": BAKE},
                {"id": "decorate", "kind": "step", "label": DECORATE},
            ],
            "edges": [{"from": "bake", "to": "decorate"}],
        }
    )


def fixture_scope(case: dict, user: UUID) -> TurnScope:
    mode = case.get("input")
    files = {
        key: Document(
            id=key,
            user_id=user,
            filename=name,
            status="processing",
            stage="indexing",
            parser_version=1,
            created_at=datetime(2026, 11, 27, tzinfo=UTC),
        )
        for key, name in (
            (SOURCE_ID, "Quy trình làm bánh 2026.pdf"),
            (ALTERNATE_ID, "Quy trình làm bánh 2025.pdf"),
        )
    }
    selected = {}
    if mode in {"selected", "attached_irrelevant", "ocr_gap"}:
        selected[SOURCE_ID] = files[SOURCE_ID]
    if mode == "many_files":
        selected = files.copy()
    parents = {}
    parent = None
    if mode in {"edit", "implicit_edit", "many_parents"}:
        parents[PARENT_ID] = (
            PARENT_MESSAGE,
            SavedDiagram(version_id=PARENT_ID, graph=_baking_graph()),
        )
    if mode == "edit":
        parent = DiagramReference(message_id=PARENT_MESSAGE, version_id=PARENT_ID)
    if mode == "many_parents":
        parents[ALTERNATE_ID] = (
            SOURCE_ID,
            SavedDiagram(
                version_id=ALTERNATE_ID,
                graph=_baking_graph().model_copy(update={"title": "Làm bánh cho khách"}),
            ),
        )

    async def lookup(ids: list[UUID]) -> dict[UUID, Document]:
        return {key: files[key] for key in ids if key in files}

    async def load(file: Document) -> StoredReading:
        error = "OCR failed" if mode == "ocr_gap" else None
        description = (
            "Khi bánh đã chín thì trang trí bánh. Nếu bánh chưa chín, tiếp tục nướng."
            if file.id == SOURCE_ID
            else "Khi bánh đã chín thì đóng hộp ngay."
        )
        model = DocumentModel(
            "fixture",
            True,
            [
                Page(number=1, width=595, height=842),
                Page(number=2, width=595, height=842, ocr_used=bool(error), error=error),
            ],
            [
                Block("p1-b1", 1, BlockKind.PARAGRAPH, f"Trộn bột. {BAKE}."),
                Block("p2-b1", 2, BlockKind.PARAGRAPH, description),
            ],
        )
        return StoredReading("a" * 64, model)

    async def find(_query: str) -> list[UUID]:
        if mode == "many_editions":
            return list(files)
        return [SOURCE_ID]

    return TurnScope(
        selected,
        lookup,
        PinnedReadings(load).read,
        find,
        parents,
        parent,
        check_readable=ensure_readable,
    )
