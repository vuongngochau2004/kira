import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from kira.capabilities.knowledge.documents.cancel import CANCEL_REASON, CancelDocument
from kira.capabilities.knowledge.documents.schemas import (
    DocumentConflictError,
    DocumentNotFoundError,
)

USER, DOC = uuid.uuid4(), uuid.uuid4()


class FakeRepository:
    def __init__(self, document: Any, cancellable: bool = True) -> None:
        self.document, self.cancellable, self.cancels = document, cancellable, []

    async def get_document(self, document_id: uuid.UUID, user_id: uuid.UUID) -> Any:
        return self.document

    async def cancel_document(
        self, document_id: uuid.UUID, user_id: uuid.UUID, reason: str
    ) -> bool:
        self.cancels.append(reason)
        return self.cancellable


class Recorder:
    def __init__(self, fail: bool = False) -> None:
        self.fail, self.calls = fail, []

    def revoke(self, task_id: str) -> None:
        self.calls.append(task_id)
        if self.fail:
            raise RuntimeError("broker down")

    async def delete_document(self, document_id: uuid.UUID) -> None:
        self.calls.append(document_id)

    async def delete(self, key: str) -> None:
        self.calls.append(key)


def _service(document: Any, cancellable: bool = True, revoke_fails: bool = False):
    repository, store, storage, queue = (
        FakeRepository(document, cancellable), Recorder(), Recorder(), Recorder(revoke_fails),
    )  # fmt: skip
    return CancelDocument(repository, store, storage, queue), repository, storage, queue  # type: ignore[arg-type]


def _document(status: str, task: str | None = "task-1") -> SimpleNamespace:
    return SimpleNamespace(status=status, processing_task_id=task, storage_path="u/f.pdf")


async def test_cancel_revokes_marks_and_cleans_even_if_revoke_fails() -> None:
    service, repository, storage, queue = _service(_document("processing"), revoke_fails=True)

    report = await service.execute(DOC, USER)

    assert report.errors == {} and queue.calls == ["task-1"]
    assert repository.cancels == [CANCEL_REASON] and storage.calls == [
        "u/f.pdf",
        "u/f.pdf.model.json",
    ]


async def test_cancelled_documents_are_left_alone() -> None:
    service, repository, storage, queue = _service(_document("cancelled"))
    assert (await service.execute(DOC, USER)).errors == {}
    assert repository.cancels == [] and storage.calls == [] and queue.calls == []


@pytest.mark.parametrize(
    ("document", "cancellable", "error"),
    [
        (None, True, DocumentNotFoundError),
        (_document("completed"), True, DocumentConflictError),
        (_document("failed", task=None), False, DocumentConflictError),
    ],
)
async def test_cancel_refusals(document: Any, cancellable: bool, error: type[Exception]) -> None:
    service, _, storage, _ = _service(document, cancellable)
    with pytest.raises(error):
        await service.execute(DOC, USER)
    assert storage.calls == []
