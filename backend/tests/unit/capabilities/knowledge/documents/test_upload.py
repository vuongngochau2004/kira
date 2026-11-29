import uuid
from typing import Any

from kira.capabilities.knowledge.documents.upload import UploadDocument, storage_path

USER = uuid.uuid4()


class FakeStorage:
    def __init__(self) -> None:
        self.uploads: list[tuple[str, bytes, str]] = []

    async def upload(self, key: str, data: bytes, content_type: str) -> None:
        self.uploads.append((key, data, content_type))


class FakeRepository:
    def __init__(self) -> None:
        self.created: dict[str, Any] = {}

    async def create_document(self, **fields: Any) -> dict[str, Any]:
        self.created = fields
        return fields


def test_storage_keys_do_not_contain_the_file_name() -> None:
    key = storage_path(USER, "Quyết định số 1280.PDF")
    assert key.startswith(f"{USER}/") and key.endswith(".pdf") and "Quyết" not in key
    assert storage_path(USER, "README").endswith(".bin")


async def test_upload_stores_the_bytes_then_creates_the_row() -> None:
    storage, repository = FakeStorage(), FakeRepository()

    await UploadDocument(repository, storage).execute(  # type: ignore[arg-type]
        user_id=USER, filename="a.docx", file_type="docx", content=b"abc", content_type="x/y"
    )

    [(key, data, content_type)] = storage.uploads
    assert (data, content_type) == (b"abc", "x/y")
    assert repository.created == {
        "user_id": USER, "filename": "a.docx", "file_type": "docx", "file_size": 3, "storage_path": key,
        "conversation_id": None, "legal": None,
    }  # fmt: skip
