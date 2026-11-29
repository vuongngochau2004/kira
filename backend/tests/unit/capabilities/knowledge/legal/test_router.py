import uuid
from datetime import datetime
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from kira.auth.dependencies import get_current_user
from kira.capabilities.knowledge.documents.vbpl import VbplError
from kira.capabilities.knowledge.legal import router as legal_router
from kira.db.session import get_session

ADMIN = SimpleNamespace(id=uuid.uuid4(), role="admin")
USER = SimpleNamespace(id=uuid.uuid4(), role="user")
DOC = uuid.uuid4()


def _document() -> Any:
    now = datetime(2026, 11, 29)
    return SimpleNamespace(
        id=DOC, user_id=ADMIN.id, filename="vbpl-1.html", file_type="html", status="uploading",
        stage=None, error_message=None, chunk_count=0, page_count=None, ocr_page_count=None,
        legal={"vbpl_id": "1"}, created_at=now, updated_at=now,
    )  # fmt: skip


class Corpus:
    async def add_url(self, url: str, admin_id: uuid.UUID) -> Any:
        if "vbpl.vn" not in url:
            raise VbplError("Không phải trang văn bản vbpl.vn")
        return _document()

    async def list(self) -> list:
        return [_document()]


class Repository:
    def __init__(self) -> None:
        self.tasks: list[str] = []

    async def update_document_processing_task(self, document_id: uuid.UUID, task_id: str) -> None:
        self.tasks.append(task_id)


def _client(monkeypatch, user: Any) -> tuple[TestClient, Repository, list]:
    repository, queued = Repository(), []
    monkeypatch.setattr(legal_router, "legal_corpus_service", lambda db: Corpus())
    monkeypatch.setattr(legal_router, "document_repository", lambda db: repository)
    monkeypatch.setattr(legal_router, "_enqueue", lambda stage, doc: queued.append(stage) or "t1")
    app = FastAPI()
    app.include_router(legal_router.router, prefix="/admin/legal")
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_session] = lambda: None
    return TestClient(app), repository, queued


def test_only_admins_manage_the_legal_corpus(monkeypatch) -> None:
    client, _, queued = _client(monkeypatch, USER)

    assert client.get("/admin/legal").status_code == 403
    assert (
        client.post("/admin/legal/import", json={"urls": ["https://vbpl.vn/x"]}).status_code == 403
    )
    assert queued == []


def test_import_queues_each_vbpl_url_and_reports_the_others(monkeypatch) -> None:
    client, repository, queued = _client(monkeypatch, ADMIN)

    response = client.post(
        "/admin/legal/import",
        json={"urls": ["https://vbpl.vn/van-ban/chi-tiet/1", "https://example.test/1"]},
    )

    assert response.status_code == 200
    ok, refused = response.json()
    assert ok["document"]["id"] == str(DOC) and ok["document"]["legal"] == {"vbpl_id": "1"}
    assert refused == {"url": "https://example.test/1", "error": "Không phải trang văn bản vbpl.vn"}
    assert queued == ["fetching"] and repository.tasks == ["t1"]
    assert client.get("/admin/legal").json()[0]["filename"] == "vbpl-1.html"
