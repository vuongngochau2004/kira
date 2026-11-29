import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from kira.capabilities.knowledge.documents.delete import DeleteDocument, remove_document_data
from kira.capabilities.knowledge.documents.schemas import DocumentNotFoundError

USER, DOC = uuid.uuid4(), uuid.uuid4()


class FakeStore:
    def __init__(self, fail: bool = False) -> None:
        self.fail, self.deleted = fail, []

    async def delete_document(self, document_id: uuid.UUID) -> None:
        if self.fail:
            raise RuntimeError("qdrant down")
        self.deleted.append(document_id)


class FakeStorage:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    async def delete(self, key: str) -> None:
        self.deleted.append(key)


class FakeRepository:
    def __init__(self, document: Any, deletable: bool = True) -> None:
        self.document, self.deletable, self.deletes = document, deletable, []

    async def get_document(self, document_id: uuid.UUID, user_id: uuid.UUID) -> Any:
        return self.document

    async def delete_document(self, document_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        self.deletes.append((document_id, user_id))
        return self.deletable


async def test_every_target_is_cleaned_even_when_one_fails() -> None:
    storage = FakeStorage()

    report = await remove_document_data(DOC, "u/f.pdf", FakeStore(fail=True), storage)  # type: ignore[arg-type]

    assert report.errors == {"qdrant": "qdrant down"}
    assert storage.deleted == ["u/f.pdf", "u/f.pdf.model.json"]


async def test_delete_soft_deletes_then_removes_external_data() -> None:
    repository, store, storage = (
        FakeRepository(SimpleNamespace(storage_path="u/f.pdf")),
        FakeStore(),
        FakeStorage(),
    )

    report = await DeleteDocument(repository, store, storage).execute(DOC, USER)  # type: ignore[arg-type]

    assert report.errors == {} and repository.deletes == [(DOC, USER)]
    assert store.deleted == [DOC] and len(storage.deleted) == 2


@pytest.mark.parametrize(
    "repository", [FakeRepository(None), FakeRepository(SimpleNamespace(storage_path="k"), False)]
)
async def test_delete_of_a_missing_document_raises_and_removes_nothing(
    repository: FakeRepository,
) -> None:
    storage = FakeStorage()
    with pytest.raises(DocumentNotFoundError):
        await DeleteDocument(repository, FakeStore(), storage).execute(DOC, USER)  # type: ignore[arg-type]
    assert storage.deleted == []


async def test_deleting_a_conversation_removes_its_attachments() -> None:
    attachment = SimpleNamespace(id=DOC, storage_path="u/a.pdf")
    repository = FakeRepository(None)

    async def conversation_documents(user_id: uuid.UUID, conversation_id: uuid.UUID) -> list:
        return [attachment]

    repository.conversation_documents = conversation_documents  # type: ignore[attr-defined]
    store, storage = FakeStore(), FakeStorage()

    await DeleteDocument(repository, store, storage).delete_attachments(USER, uuid.uuid4())  # type: ignore[arg-type]

    assert repository.deletes == [(DOC, USER)]
    assert store.deleted == [DOC] and storage.deleted == ["u/a.pdf", "u/a.pdf.model.json"]
