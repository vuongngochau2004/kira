import uuid
from types import SimpleNamespace
from typing import Any

import httpx

from kira.capabilities.knowledge.documents.fetch import FetchLegalDocument
from kira.capabilities.knowledge.documents.vbpl import VbplDocument, VbplError

DOC, ADMIN = uuid.uuid4(), uuid.uuid4()
URL = "https://vbpl.vn/van-ban/chi-tiet/139264"


class Repository:
    def __init__(self, legal: dict | None, status: str = "uploading") -> None:
        self.document = SimpleNamespace(
            id=DOC, status=status, storage_path="legal/x.html", legal=legal
        )
        self.statuses: list[dict] = []
        self.fetched: tuple | None = None

    async def get_document(self, document_id: uuid.UUID, user_id: uuid.UUID) -> Any:
        return self.document

    async def update_document_status(self, **kwargs: Any) -> None:
        self.statuses.append(kwargs)

    async def record_fetch(self, *args: Any) -> None:
        self.fetched = args


class Storage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    async def upload(self, key: str, data: bytes, content_type: str = "") -> None:
        self.objects[key] = data


async def test_the_page_text_becomes_the_original_file_and_its_metadata_legal() -> None:
    repository, storage = Repository({"source_url": URL, "vbpl_id": "139264"}), Storage()
    legal = {"number": "45/2019/QH14", "vbpl_id": "139264", "status": "HHL1P"}

    async def fetch(url: str) -> VbplDocument:
        assert url == URL
        return VbplDocument(legal, "<p>Điều 1.</p>")

    result = await FetchLegalDocument(repository, storage, fetch).execute(DOC, ADMIN)  # type: ignore[arg-type]

    assert result.success
    assert repository.statuses == [
        {"document_id": DOC, "status": "processing", "stage": "fetching"}
    ]
    assert storage.objects["legal/x.html"] == "<p>Điều 1.</p>".encode()
    assert repository.fetched == (DOC, "45/2019/QH14.html", len("<p>Điều 1.</p>".encode()), legal)


async def test_an_unreadable_page_fails_the_document_with_the_reason() -> None:
    for error in (VbplError("Trang vbpl.vn không còn dữ liệu"), httpx.ConnectError("down")):
        repository = Repository({"source_url": URL})

        async def fetch(url: str, error: Exception = error) -> VbplDocument:
            raise error

        result = await FetchLegalDocument(repository, Storage(), fetch).execute(DOC, ADMIN)  # type: ignore[arg-type]

        assert not result.success and repository.fetched is None
        assert repository.statuses[-1]["status"] == "failed"
        assert "vbpl.vn" in repository.statuses[-1]["error_message"]


async def test_a_cancelled_document_is_not_fetched() -> None:
    async def fetch(url: str) -> VbplDocument:
        raise AssertionError("must not fetch")

    repository = Repository({"source_url": URL}, status="cancelled")
    result = await FetchLegalDocument(repository, Storage(), fetch).execute(DOC, ADMIN)  # type: ignore[arg-type]

    assert result.cancelled and repository.statuses == []
