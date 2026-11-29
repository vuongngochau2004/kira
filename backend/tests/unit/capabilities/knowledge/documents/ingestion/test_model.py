from kira.capabilities.knowledge.documents.ingestion.model import (
    Block,
    BlockKind,
    DocumentModel,
    Page,
)


def _model() -> DocumentModel:
    return DocumentModel(
        parser="pymupdf",
        paginated=True,
        pages=[
            Page(number=1, width=595.0, height=842.0, ocr_used=False, ocr_confidence=None),
            Page(number=2, width=595.0, height=842.0, ocr_used=True, ocr_confidence=0.91),
        ],
        blocks=[
            Block(
                id="p1-b0",
                page=1,
                kind=BlockKind.HEADING,
                text="Chương I",
                level=1,
                bbox=(50.0, 60.0, 300.0, 80.0),
            ),
            Block(id="p2-b0", page=2, kind=BlockKind.PARAGRAPH, text="Nội dung", bbox=None),
        ],
    )


def test_document_model_round_trips_through_json() -> None:
    model = _model()

    restored = DocumentModel.from_json(model.to_json())

    assert restored == model
    assert restored.blocks[0].kind is BlockKind.HEADING
    assert restored.blocks[0].bbox == (50.0, 60.0, 300.0, 80.0)


def test_document_model_reports_ocr_pages_and_text() -> None:
    model = _model()

    assert model.page_count == 2
    assert model.ocr_page_count == 1
    assert model.has_text
    assert not DocumentModel(parser="text", paginated=False, pages=[], blocks=[]).has_text
