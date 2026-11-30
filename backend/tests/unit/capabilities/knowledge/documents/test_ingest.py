import uuid
from types import SimpleNamespace
from typing import Any

from kira.capabilities.knowledge.documents.ingest import IndexDocument, ParseDocument, model_key
from kira.capabilities.knowledge.documents.ingestion.model import Block, BlockKind, DocumentModel
from kira.constants import ERR_NO_CONTENT, DocumentStatus

DOC_ID, USER_ID = uuid.uuid4(), uuid.uuid4()


class FakeRepository:
    def __init__(self, status: str = DocumentStatus.UPLOADING.value, file_type: str = "md") -> None:
        self.document = SimpleNamespace(
            id=DOC_ID,
            status=status,
            storage_path="u/doc.md",
            file_type=file_type,
            filename="quy-trinh.md",
            legal=None,
        )
        self.legal_updates: list[dict] = []
        self.statuses: list[dict[str, Any]] = []
        self.parse_result: tuple | None = None
        self.rows: list[dict] | None = None

    async def get_document(self, document_id: uuid.UUID, user_id: uuid.UUID) -> Any:
        return self.document

    async def update_document_status(self, **kwargs: Any) -> None:
        self.statuses.append(kwargs)
        if self.document.status != DocumentStatus.CANCELLED.value:
            self.document.status = kwargs["status"]

    async def update_legal(self, document_id: uuid.UUID, values: dict) -> None:
        self.legal_updates.append(values)

    async def record_parse_result(self, *args: Any) -> None:
        self.parse_result = args

    async def replace_chunks(self, document_id: uuid.UUID, rows: list[dict]) -> None:
        self.rows = rows


class FakeStorage:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects

    async def download(self, key: str) -> bytes:
        return self.objects[key]

    async def upload(self, key: str, data: bytes, content_type: str = "") -> str:
        self.objects[key] = data
        return key


class FakeEmbedding:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        if self.error:
            raise self.error
        return [[0.1, 0.2] for _ in texts]


class FakeVectorStore:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.points: list[Any] = []

    async def delete_document(self, document_id: uuid.UUID) -> None:
        self.calls.append("delete")

    async def upsert(self, points: list[Any]) -> None:
        self.calls.append("upsert")
        self.points = points


class NoOCR:
    async def recognize(self, image_bytes: bytes, language: str | None = None) -> Any:
        raise AssertionError("text files are never OCR'd")


def _model() -> DocumentModel:
    return DocumentModel(
        parser="markdown",
        paginated=False,
        blocks=[
            Block(id="p1-b0", page=1, kind=BlockKind.HEADING, text="Tiếp nhận hồ sơ", level=1),
            Block(id="p1-b1", page=1, kind=BlockKind.PARAGRAPH, text="Bộ phận một cửa tiếp nhận."),
        ],
    )


def _indexer(repository: FakeRepository, storage: FakeStorage, **kwargs: Any) -> IndexDocument:
    return IndexDocument(
        repository=repository,
        storage=storage,
        embedding=kwargs.get("embedding", FakeEmbedding()),
        vector_store=kwargs.get("vector_store", FakeVectorStore()),
        max_tokens=400,
        embedding_model="BAAI/bge-m3",
    )


async def test_parse_stores_the_document_model_and_page_statistics() -> None:
    repository = FakeRepository()
    storage = FakeStorage({"u/doc.md": "# Tiếp nhận hồ sơ\n\nBộ phận một cửa tiếp nhận.".encode()})

    result = await ParseDocument(repository, storage, NoOCR(), FakeVectorStore()).execute(
        DOC_ID, USER_ID
    )

    assert result.success
    model = DocumentModel.from_json(storage.objects[model_key("u/doc.md")])
    assert [b.text for b in model.blocks] == ["Tiếp nhận hồ sơ", "Bộ phận một cửa tiếp nhận."]
    assert repository.statuses[0] == {
        "document_id": DOC_ID,
        "status": "processing",
        "stage": "parsing",
    }
    assert repository.parse_result == (DOC_ID, 0, 0, model.version)
    # An attachment is ready once parsed: it is never indexed.
    assert repository.statuses[-1] == {"document_id": DOC_ID, "status": "completed"}


async def test_parse_fails_a_document_without_text_and_unindexes_it() -> None:
    """A reprocessed document that now fails must not stay searchable with its old chunks."""
    repository = FakeRepository(status=DocumentStatus.COMPLETED.value)
    repository.rows = [{"index": 0}]
    storage = FakeStorage({"u/doc.md": b"   \n\n  "})
    vectors = FakeVectorStore()

    result = await ParseDocument(repository, storage, NoOCR(), vectors).execute(DOC_ID, USER_ID)

    assert not result.success
    assert vectors.calls == ["delete"] and repository.rows == []
    assert repository.statuses[-1]["status"] == "failed"
    assert repository.statuses[-1]["error_message"] == ERR_NO_CONTENT


async def test_index_writes_vectors_then_rows_and_completes() -> None:
    repository = FakeRepository(status=DocumentStatus.PROCESSING.value)
    storage = FakeStorage({model_key("u/doc.md"): _model().to_json()})
    vectors = FakeVectorStore()

    result = await _indexer(repository, storage, vector_store=vectors).execute(DOC_ID, USER_ID)

    assert result.success and result.chunk_count == 1
    assert vectors.calls == ["delete", "upsert"]
    [point] = vectors.points
    assert point.payload["user_id"] == str(USER_ID)
    assert point.payload["filename"] == "quy-trinh.md"
    assert point.payload["heading_path"] == ["Tiếp nhận hồ sơ"]
    assert point.payload["boxes"] == []  # markdown has no layout boxes
    assert point.sparse.indices and len(point.dense) == 2
    [row] = repository.rows or []
    assert row["content"] == "Tiếp nhận hồ sơ\nBộ phận một cửa tiếp nhận."
    assert row["qdrant_point_id"] == point.id
    assert row["embedding_model"] == "BAAI/bge-m3"
    assert repository.statuses[-1] == {
        "document_id": DOC_ID,
        "status": "completed",
        "chunk_count": 1,
    }


LEGAL = {"number": "45/2019/QH14", "title": "Bộ luật Lao động", "status": "HHL1P"}


async def test_parse_queues_indexing_only_for_a_legal_document() -> None:
    repository = FakeRepository()
    repository.document.legal = LEGAL
    storage = FakeStorage({"u/doc.md": "Điều 1. Phạm vi\nNội dung.".encode()})

    result = await ParseDocument(repository, storage, NoOCR(), FakeVectorStore()).execute(
        DOC_ID, USER_ID
    )

    assert result.success and result.needs_index
    assert all(status["status"] != "completed" for status in repository.statuses)


async def test_a_legal_document_is_indexed_per_article_with_its_validity() -> None:
    repository = FakeRepository(status=DocumentStatus.PROCESSING.value)
    repository.document.legal = LEGAL
    model = DocumentModel(
        parser="html",
        paginated=False,
        blocks=[
            Block(
                id="b0", page=1, kind=BlockKind.HEADING, text="Điều 35. Quyền đơn phương", level=4
            ),
            Block(id="b1", page=1, kind=BlockKind.PARAGRAPH, text="1. Người lao động có quyền."),
        ],
    )
    storage = FakeStorage({model_key("u/doc.md"): model.to_json()})
    vectors = FakeVectorStore()

    result = await _indexer(repository, storage, vector_store=vectors).execute(DOC_ID, USER_ID)

    assert result.success
    [point] = vectors.points
    assert point.payload | {"legal": True} == point.payload
    assert (point.payload["in_force"], point.payload["number"]) == (True, "45/2019/QH14")
    assert point.payload["provision"] == "D35"
    assert repository.rows and repository.rows[0]["metadata"]["provision"] == "D35"
    assert repository.legal_updates == [{"parser_warnings": []}]


async def test_index_stops_for_a_cancelled_document() -> None:
    repository = FakeRepository(status=DocumentStatus.CANCELLED.value)
    vectors = FakeVectorStore()

    result = await _indexer(repository, FakeStorage({}), vector_store=vectors).execute(
        DOC_ID, USER_ID
    )

    assert result.cancelled
    assert vectors.calls == [] and repository.rows is None


async def test_index_failure_removes_vectors_and_marks_the_document_failed() -> None:
    repository = FakeRepository(status=DocumentStatus.PROCESSING.value)
    storage = FakeStorage({model_key("u/doc.md"): _model().to_json()})
    vectors = FakeVectorStore()

    result = await _indexer(
        repository, storage, embedding=FakeEmbedding(RuntimeError("TEI down")), vector_store=vectors
    ).execute(DOC_ID, USER_ID)

    assert not result.success and "TEI down" in (result.error or "")
    assert vectors.calls == ["delete"] and repository.rows == []
    assert repository.statuses[-1]["status"] == "failed"


async def test_parse_failure_explains_pages_that_needed_ocr(monkeypatch) -> None:
    from kira.capabilities.knowledge.documents import ingest
    from kira.capabilities.knowledge.documents.ingestion.model import Page

    async def scanned(path: str, file_type: str, ocr: object, *, on_ocr) -> DocumentModel:
        error = "OCR failed: OCR is disabled or not configured"
        pages = [Page(number=n, width=595, height=842, ocr_used=True, error=error) for n in (1, 2)]
        return DocumentModel(parser="pymupdf", paginated=True, pages=pages, blocks=[])

    monkeypatch.setattr(ingest, "parse_file", scanned)
    repository = FakeRepository(file_type="pdf")
    storage = FakeStorage({"u/doc.md": b"%PDF"})

    result = await ParseDocument(repository, storage, NoOCR(), FakeVectorStore()).execute(
        DOC_ID, USER_ID
    )

    assert not result.success
    message = repository.statuses[-1]["error_message"]
    assert message.startswith(ERR_NO_CONTENT)
    assert "2 page(s) need OCR" in message and "not configured" in message


class BrokenStorage(FakeStorage):
    async def upload(self, key: str, data: bytes, content_type: str = "") -> str:
        raise RuntimeError("MinIO 500")


async def test_a_storage_failure_after_parsing_fails_the_document_instead_of_leaving_it_processing() -> (
    None
):
    repository = FakeRepository()
    storage = BrokenStorage({"u/doc.md": "# Tiêu đề\n\nNội dung.".encode()})

    result = await ParseDocument(repository, storage, NoOCR(), FakeVectorStore()).execute(
        DOC_ID, USER_ID
    )

    assert not result.success and "MinIO 500" in (result.error or "")
    assert repository.statuses[-1]["status"] == "failed"
