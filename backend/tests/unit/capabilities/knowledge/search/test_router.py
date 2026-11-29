import uuid
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from kira.auth.dependencies import get_current_user
from kira.capabilities.knowledge.search import router as search_router
from kira.capabilities.knowledge.search.schemas import SearchHit

USER = SimpleNamespace(id=uuid.uuid4())


class FakeSearch:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def execute(self, query: str, user_id: uuid.UUID, limit: int = 8) -> list[SearchHit]:
        self.calls.append((query, user_id, limit))
        return [
            SearchHit(
                id="p1",
                document_id="d1",
                filename="quy-che.pdf",
                chunk_index=0,
                section=1,
                text="Thời hạn 3 ngày.",
                score=0.9,
                reranked=True,
                page_start=2,
                page_end=2,
                heading_path=["Điều 5. Thời hạn"],
            )
        ]


def _client(fake: FakeSearch, monkeypatch) -> TestClient:
    app = FastAPI()
    app.include_router(search_router.router, prefix="/search")
    app.dependency_overrides[get_current_user] = lambda: USER
    app.dependency_overrides[search_router.limit_search] = lambda: None
    monkeypatch.setattr(search_router, "search_service", lambda: fake)
    return TestClient(app)


def test_search_returns_hits_for_the_current_user(monkeypatch) -> None:
    fake = FakeSearch()

    response = _client(fake, monkeypatch).post("/search", json={"query": "thời hạn", "limit": 3})

    assert response.status_code == 200
    body = response.json()
    assert body["hits"][0]["filename"] == "quy-che.pdf"
    assert body["hits"][0]["page_start"] == 2
    assert fake.calls == [("thời hạn", USER.id, 3)]


def test_search_rejects_an_empty_query(monkeypatch) -> None:
    response = _client(FakeSearch(), monkeypatch).post("/search", json={"query": ""})

    assert response.status_code == 422
