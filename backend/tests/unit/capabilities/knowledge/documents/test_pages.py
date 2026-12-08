import uuid
from types import SimpleNamespace

import pymupdf
import pytest

from kira.capabilities.knowledge.documents.ingest import model_key
from kira.capabilities.knowledge.documents.ingestion.model import (
    Block,
    BlockKind,
    DocumentModel,
    Page,
)
from kira.capabilities.knowledge.documents.pages import DocumentPages
from kira.capabilities.knowledge.documents.schemas import (
    DocumentNotFoundError,
    PageNotAvailableError,
    PageUnreadableError,
)

DOC, USER = uuid.uuid4(), uuid.uuid4()


def _pdf(pages: int) -> bytes:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=200, height=300)
    return doc.tobytes()


class FakeRepository:
    def __init__(self, document: object | None) -> None:
        self.document = document

    async def get_document(self, document_id: uuid.UUID, user_id: uuid.UUID) -> object | None:
        return self.document if (document_id, user_id) == (DOC, USER) else None


class FakeStorage:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects

    async def download(self, key: str) -> bytes:
        if key not in self.objects:
            raise FileNotFoundError(key)
        return self.objects[key]


def _document(file_type: str = "pdf", parser_version: int | None = 1) -> SimpleNamespace:
    return SimpleNamespace(
        id=DOC,
        filename="Quy chế.pdf",
        storage_path="u/a.pdf",
        file_type=file_type,
        parser_version=parser_version,
    )


MODEL = DocumentModel(
    parser="pymupdf",
    paginated=True,
    pages=[
        Page(number=1, width=200, height=300),
        Page(number=2, width=200, height=300, ocr_used=True, error="OCR failed: down"),
    ],
)


async def test_pages_come_from_the_stored_document_model() -> None:
    storage = FakeStorage({model_key("u/a.pdf"): MODEL.to_json()})

    pages = await DocumentPages(FakeRepository(_document()), storage).list(DOC, USER)

    assert [page["number"] for page in pages] == [1, 2]
    assert pages[1]["ocr_used"] and pages[1]["error"] == "OCR failed: down"


async def test_read_returns_only_the_physical_pages_blocks_in_reading_order() -> None:
    first = Block("b1", 2, BlockKind.HEADING, "Điều 1", bbox=(10, 20, 30, 40))
    second = Block("b2", 2, BlockKind.PARAGRAPH, "Thời hạn")
    model = DocumentModel(
        parser="pymupdf",
        paginated=True,
        pages=[
            Page(1, 200, 300),
            Page(2, 200, 300, ocr_used=True, ocr_confidence=0.82, error="partial OCR"),
        ],
        blocks=[Block("b0", 1, BlockKind.PARAGRAPH, "Trang đầu"), first, second],
    )
    pages = DocumentPages(
        FakeRepository(_document()), FakeStorage({model_key("u/a.pdf"): model.to_json()})
    )

    result = await pages.read(DOC, USER, 2)

    assert (result.filename, result.number, result.blocks) == ("Quy chế.pdf", 2, [first, second])
    assert (result.ocr_used, result.ocr_confidence, result.error) == (True, 0.82, "partial OCR")


@pytest.mark.parametrize(
    ("page", "parser_version", "model", "error_type", "reason"),
    [
        (0, 1, MODEL, PageNotAvailableError, "page 0"),
        (3, 1, MODEL, PageNotAvailableError, "page 3"),
        (1, 1, MODEL, PageUnreadableError, "no readable text"),
        (2, 1, MODEL, PageUnreadableError, "OCR failed: down"),
        (1, None, MODEL, PageNotAvailableError, "not been parsed"),
        (1, 1, None, PageNotAvailableError, "model is unavailable"),
        (
            1,
            1,
            DocumentModel(parser="docx", paginated=False),
            PageNotAvailableError,
            "no physical pages",
        ),
    ],
)
async def test_read_reports_why_evidence_is_unavailable(
    page, parser_version, model, error_type, reason
):
    objects = {model_key("u/a.pdf"): model.to_json()} if model is not None else {}
    pages = DocumentPages(
        FakeRepository(_document(parser_version=parser_version)), FakeStorage(objects)
    )

    with pytest.raises(error_type, match=reason) as error:
        await pages.read(DOC, USER, page)
    assert type(error.value) is error_type


async def test_read_denies_another_user_before_accessing_storage() -> None:
    pages = DocumentPages(FakeRepository(_document()), FakeStorage({}))
    with pytest.raises(DocumentNotFoundError, match=str(DOC)):
        await pages.read(DOC, uuid.uuid4(), 1)


async def test_a_document_that_was_never_parsed_has_no_pages() -> None:
    pages = await DocumentPages(
        FakeRepository(_document(parser_version=None)), FakeStorage({})
    ).list(DOC, USER)

    assert pages == []


async def test_render_returns_a_png_scaled_by_zoom() -> None:
    storage = FakeStorage({"u/a.pdf": _pdf(2)})

    image = await DocumentPages(FakeRepository(_document()), storage).render(DOC, USER, 2, zoom=1.5)

    pixmap = pymupdf.Pixmap(image)
    assert image.startswith(b"\x89PNG") and (pixmap.width, pixmap.height) == (300, 450)


@pytest.mark.parametrize(("document", "page"), [(_document(), 3), (_document("docx"), 1)])
async def test_render_rejects_missing_pages_and_non_pdf_files(document: object, page: int) -> None:
    storage = FakeStorage({"u/a.pdf": _pdf(2)})

    with pytest.raises(PageNotAvailableError):
        await DocumentPages(FakeRepository(document), storage).render(DOC, USER, page, zoom=1.0)


async def test_documents_of_other_users_are_not_found() -> None:
    with pytest.raises(DocumentNotFoundError):
        await DocumentPages(FakeRepository(None), FakeStorage({})).list(DOC, USER)


async def test_original_returns_the_upload_with_its_name_and_type() -> None:
    stored = await DocumentPages(
        FakeRepository(_document()), FakeStorage({"u/a.pdf": b"%PDF"})
    ).original(DOC, USER)

    assert (stored.filename, stored.data, stored.media_type) == (
        "Quy chế.pdf",
        b"%PDF",
        "application/pdf",
    )


async def test_a_cancelled_document_without_stored_objects_is_not_found_not_an_error() -> None:
    pages = DocumentPages(FakeRepository(_document()), FakeStorage({}))

    assert await pages.list(DOC, USER) == []
    with pytest.raises(DocumentNotFoundError):
        await pages.original(DOC, USER)
    with pytest.raises(DocumentNotFoundError):
        await pages.render(DOC, USER, 1, zoom=1.0)


async def test_text_is_the_parsed_document_as_markdown_without_headers() -> None:
    model = DocumentModel(
        parser="docx",
        paginated=False,
        blocks=[
            Block("h", 1, BlockKind.HEADER, "Công ty ABC"),
            Block("t", 1, BlockKind.HEADING, "Quy trình", level=2),
            Block("p", 1, BlockKind.PARAGRAPH, "Nộp hồ sơ."),
            Block("l", 1, BlockKind.LIST_ITEM, "Kiểm tra"),
            Block("n", 1, BlockKind.LIST_ITEM, "2. Duyệt"),
            Block("e", 1, BlockKind.PARAGRAPH, "  "),
        ],
    )
    pages = DocumentPages(
        FakeRepository(_document("docx")), FakeStorage({model_key("u/a.pdf"): model.to_json()})
    )

    assert await pages.text(DOC, USER) == "## Quy trình\n\nNộp hồ sơ.\n\n- Kiểm tra\n\n2. Duyệt"


async def test_text_of_a_document_still_being_read_is_unavailable() -> None:
    pages = DocumentPages(FakeRepository(_document(parser_version=None)), FakeStorage({}))

    with pytest.raises(PageNotAvailableError):
        await pages.text(DOC, USER)
