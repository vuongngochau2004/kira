import uuid
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from kira.auth.dependencies import get_current_user
from kira.capabilities.knowledge.documents import router as documents_router
from kira.capabilities.knowledge.documents.schemas import (
    CleanupReport,
    DocumentConflictError,
    DocumentNotFoundError,
    PageNotAvailableError,
    StoredFile,
)
from kira.db.session import get_session

USER = SimpleNamespace(id=uuid.uuid4())
DOC = uuid.uuid4()


class FakePages:
    async def list(self, document_id: uuid.UUID, user_id: uuid.UUID) -> list[dict]:
        return [{"number": 1, "width": 595.0, "height": 842.0, "ocr_used": True, "error": None}]

    async def render(self, document_id: uuid.UUID, user_id: uuid.UUID, page: int, zoom: float):
        if page > 1:
            raise PageNotAvailableError("page 2 of 1")
        return b"\x89PNG-image"

    async def original(self, document_id: uuid.UUID, user_id: uuid.UUID) -> StoredFile:
        return StoredFile("Quyết định 1280.pdf", b"%PDF", "application/pdf")


class FakeLifecycle:
    def __init__(self, error: Exception | None = None) -> None:
        self.error, self.calls = error, []

    async def execute(self, document_id: uuid.UUID, user_id: uuid.UUID) -> CleanupReport:
        self.calls.append((document_id, user_id))
        if self.error:
            raise self.error
        return CleanupReport({"minio": "timeout"})


class FakeRepository:
    def __init__(self, document: Any) -> None:
        self.document, self.task_ids = document, []

    async def get_document(self, document_id: uuid.UUID, user_id: uuid.UUID) -> Any:
        return self.document

    async def update_document_processing_task(self, document_id: uuid.UUID, task_id: str) -> None:
        self.task_ids.append(task_id)

    async def claim_for_processing(
        self, document_id: uuid.UUID, user_id: uuid.UUID, stage: str
    ) -> bool:
        if self.document.status in ("uploading", "processing", "cancelled"):
            return False
        self.document.status = "processing"
        return True

    async def update_document_status(
        self, document_id: uuid.UUID, status: str, **kwargs: Any
    ) -> None:
        self.document.status = status


def _client(monkeypatch, document: Any = None) -> tuple[TestClient, FakeRepository]:
    repository = FakeRepository(document)
    monkeypatch.setattr(documents_router, "document_pages_service", lambda db: FakePages())
    monkeypatch.setattr(documents_router, "document_repository", lambda db: repository)
    monkeypatch.setattr(documents_router, "_enqueue_index", lambda d, u: "task-1")
    monkeypatch.setattr(documents_router, "_enqueue_parse", lambda d, u: "task-parse")
    app = FastAPI()
    app.include_router(documents_router.router, prefix="/documents")
    app.dependency_overrides[get_current_user] = lambda: USER
    app.dependency_overrides[get_session] = lambda: None
    return TestClient(app), repository


def test_page_list(monkeypatch) -> None:
    client, _ = _client(monkeypatch)

    response = client.get(f"/documents/{DOC}/pages")

    assert response.status_code == 200
    assert response.json()["pages"][0]["ocr_used"] is True


def test_page_image_is_a_cacheable_png_and_missing_pages_are_404(monkeypatch) -> None:
    client, _ = _client(monkeypatch)

    image = client.get(f"/documents/{DOC}/pages/1/image?zoom=2")
    missing = client.get(f"/documents/{DOC}/pages/2/image")
    too_big = client.get(f"/documents/{DOC}/pages/1/image?zoom=9")

    assert image.status_code == 200 and image.content == b"\x89PNG-image"
    assert image.headers["content-type"] == "image/png"
    assert image.headers["cache-control"] == "private, max-age=3600"
    assert missing.status_code == 404 and too_big.status_code == 422


def test_reindex_queues_the_index_stage_for_a_parsed_document(monkeypatch) -> None:
    document = SimpleNamespace(id=DOC, status="completed", parser_version=1)
    client, repository = _client(monkeypatch, document)

    response = client.post(f"/documents/{DOC}/reindex")

    assert response.status_code == 200 and response.json()["processing_task_id"] == "task-1"
    assert repository.task_ids == ["task-1"]


def test_reindex_refuses_active_or_unparsed_documents(monkeypatch) -> None:
    for document in (
        SimpleNamespace(id=DOC, status="processing", parser_version=1),
        SimpleNamespace(id=DOC, status="failed", parser_version=None),
    ):
        client, repository = _client(monkeypatch, document)
        assert client.post(f"/documents/{DOC}/reindex").status_code == 409
        assert repository.task_ids == []

    client, _ = _client(monkeypatch, None)
    assert client.post(f"/documents/{DOC}/reindex").status_code == 404


def test_process_queues_parsing_unless_the_document_is_busy(monkeypatch) -> None:
    client, repository = _client(monkeypatch, SimpleNamespace(id=DOC, status="failed"))
    response = client.post(f"/documents/{DOC}/process")
    assert response.json()["processing_task_id"] == "task-parse"
    assert repository.task_ids == ["task-parse"]
    # A second click before the worker starts finds the document claimed.
    assert client.post(f"/documents/{DOC}/process").status_code == 409
    assert repository.task_ids == ["task-parse"]

    client, _ = _client(monkeypatch, SimpleNamespace(id=DOC, status="uploading"))
    assert client.post(f"/documents/{DOC}/process").status_code == 409


def test_malformed_document_ids_are_rejected_not_500(monkeypatch) -> None:
    client, _ = _client(monkeypatch)
    assert client.get("/documents/not-a-uuid").status_code == 422
    assert client.delete("/documents/not-a-uuid").status_code == 422


def test_download_encodes_a_vietnamese_file_name(monkeypatch) -> None:
    client, _ = _client(monkeypatch)

    response = client.get(f"/documents/{DOC}/download")

    assert response.status_code == 200 and response.content == b"%PDF"
    assert response.headers["content-disposition"] == (
        "inline; filename*=UTF-8''Quy%E1%BA%BFt%20%C4%91%E1%BB%8Bnh%201280.pdf"
    )


def test_cancel_and_delete_map_service_errors(monkeypatch) -> None:
    client, _ = _client(monkeypatch)
    cases = [
        ("cancel_document_service", "post", "cancel", None, 200),
        ("cancel_document_service", "post", "cancel", DocumentNotFoundError(), 404),
        ("cancel_document_service", "post", "cancel", DocumentConflictError("done"), 409),
        ("delete_document_service", "delete", "", None, 200),
        ("delete_document_service", "delete", "", DocumentNotFoundError(), 404),
    ]
    for factory, method, action, error, expected in cases:
        service = FakeLifecycle(error)
        monkeypatch.setattr(documents_router, factory, lambda db, s=service: s)
        url = f"/documents/{DOC}/{action}".rstrip("/")
        response = getattr(client, method)(url)
        assert response.status_code == expected, (factory, error)
        assert service.calls == [(DOC, USER.id)]

    cancel = FakeLifecycle()
    monkeypatch.setattr(documents_router, "cancel_document_service", lambda db: cancel)
    body = client.post(f"/documents/{DOC}/cancel").json()
    assert body["status"] == "cancelled" and body["cleanup_errors"] == {"minio": "timeout"}


def test_a_broker_failure_fails_the_document_instead_of_leaving_it_processing(monkeypatch) -> None:
    document = SimpleNamespace(id=DOC, status="completed")
    client, repository = _client(monkeypatch, document)

    def broken(document_id: uuid.UUID, user_id: uuid.UUID) -> str:
        raise ConnectionError("redis down")

    monkeypatch.setattr(documents_router, "_enqueue_parse", broken)

    assert client.post(f"/documents/{DOC}/process").status_code == 503
    assert document.status == "failed" and repository.task_ids == []
