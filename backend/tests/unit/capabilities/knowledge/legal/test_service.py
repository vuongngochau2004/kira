import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from kira.capabilities.knowledge.documents.vbpl import VbplError
from kira.capabilities.knowledge.legal.schemas import (
    LegalDocumentBusyError,
    LegalDocumentNotFoundError,
)
from kira.capabilities.knowledge.legal.service import LegalCorpus

ADMIN, OWNER, DOC = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


class Repository:
    def __init__(self, existing: Any = None, claimable: bool = True) -> None:
        self.existing, self.claimable = existing, claimable
        self.created: dict | None = None
        self.claims: list[tuple] = []
        self.legal: dict = {"status": "CHL", "status_name": "Còn hiệu lực"}

    async def find_legal(self, vbpl_id: str) -> Any:
        return self.existing

    async def get_legal(self, document_id: uuid.UUID) -> Any:
        return self.existing

    async def create_document(self, **kwargs: Any) -> Any:
        self.created = kwargs
        return SimpleNamespace(id=DOC, **kwargs)

    async def claim_for_processing(
        self, document_id: uuid.UUID, user_id: uuid.UUID, stage: str
    ) -> bool:
        self.claims.append((document_id, user_id, stage))
        return self.claimable

    async def update_legal(self, document_id: uuid.UUID, values: dict) -> dict | None:
        if self.existing is None:
            return None
        self.legal |= values
        return self.legal


class Store:
    def __init__(self) -> None:
        self.payloads: list[tuple] = []

    async def set_payload(self, document_id: uuid.UUID, values: dict) -> None:
        self.payloads.append((document_id, values))


def _corpus(repository: Repository, store: Store | None = None) -> LegalCorpus:
    return LegalCorpus(repository, None, None, store or Store())  # type: ignore[arg-type]


async def test_a_new_url_creates_a_document_to_fetch() -> None:
    repository = Repository()

    document = await _corpus(repository).add_url(
        "https://vbpl.vn/van-ban/chi-tiet/x--139264", ADMIN
    )

    assert document.user_id == ADMIN and document.file_type == "html"
    assert repository.created and repository.created["legal"] == {
        "source_url": "https://vbpl.vn/van-ban/chi-tiet/139264",
        "vbpl_id": "139264",
    }
    assert repository.created["storage_path"].startswith("legal/")


async def test_a_known_url_refreshes_the_same_document_or_reports_it_busy() -> None:
    existing = SimpleNamespace(id=DOC, user_id=OWNER, legal={"source_url": "u"})
    repository = Repository(existing)

    assert (
        await _corpus(repository).add_url("https://vbpl.vn/van-ban/chi-tiet/1", ADMIN) is existing
    )
    assert repository.created is None and repository.claims == [(DOC, OWNER, "fetching")]

    with pytest.raises(LegalDocumentBusyError):
        await _corpus(Repository(existing, claimable=False)).add_url(
            "https://vbpl.vn/van-ban/chi-tiet/1", ADMIN
        )
    with pytest.raises(VbplError):
        await _corpus(repository).add_url("https://example.test/van-ban/chi-tiet/1", ADMIN)


async def test_refresh_fetches_a_page_again_but_parses_an_uploaded_file_again() -> None:
    page = SimpleNamespace(id=DOC, user_id=OWNER, legal={"source_url": "u"})
    upload = SimpleNamespace(id=DOC, user_id=OWNER, legal={"number": "01/2024/TT-BLĐTBXH"})

    assert (await _corpus(Repository(page)).refresh(DOC))[1] == "fetching"
    assert (await _corpus(Repository(upload)).refresh(DOC))[1] == "parsing"
    with pytest.raises(LegalDocumentNotFoundError):
        await _corpus(Repository()).refresh(DOC)


async def test_marking_a_document_out_of_force_updates_search_without_reindexing() -> None:
    repository, store = Repository(SimpleNamespace(id=DOC)), Store()

    legal = await _corpus(repository, store).update(DOC, "HHL", "Bộ luật 45/2019/QH14")

    assert (legal["status"], legal["status_name"]) == ("HHL", "Hết hiệu lực toàn bộ")
    assert legal["replaced_by"] == "Bộ luật 45/2019/QH14"
    assert store.payloads == [(DOC, {"in_force": False, "status_name": "Hết hiệu lực toàn bộ"})]
    with pytest.raises(LegalDocumentNotFoundError):
        await _corpus(Repository()).update(DOC, "CHL", None)
