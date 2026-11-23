import uuid
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from kira.auth.dependencies import get_current_user
from kira.db.session import get_session
from kira.documents import router as documents_router
from kira.documents.pages import PageNotAvailableError

USER = SimpleNamespace(id=uuid.uuid4())
DOC = uuid.uuid4()


class FakePages:
    async def list(self, document_id: uuid.UUID, user_id: uuid.UUID) -> list[dict]:
        return [{"number": 1, "width": 595.0, "height": 842.0, "ocr_used": True, "error": None}]

    async def render(self, document_id: uuid.UUID, user_id: uuid.UUID, page: int, zoom: float):
        if page > 1:
            raise PageNotAvailableError("page 2 of 1")
        return b"\x89PNG-image"


class FakeRepository:
    def __init__(self, document: Any) -> None:
        self.document, self.task_ids = document, []

    async def get_document(self, document_id: uuid.UUID, user_id: uuid.UUID) -> Any:
        return self.document

    async def update_document_processing_task(self, document_id: uuid.UUID, task_id: str) -> None:
        self.task_ids.append(task_id)


def _client(monkeypatch, document: Any = None) -> tuple[TestClient, FakeRepository]:
    repository = FakeRepository(document)
    monkeypatch.setattr(documents_router, "document_pages_service", lambda db: FakePages())
    monkeypatch.setattr(documents_router, "document_repository", lambda db: repository)
    monkeypatch.setattr(documents_router, "_enqueue_document_indexing", lambda d, u: "task-1")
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
