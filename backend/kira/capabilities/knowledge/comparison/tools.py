"""Host-bound, read-only capabilities used by the comparison agent."""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from uuid import UUID

from kira.capabilities.knowledge.comparison.repository import EvidenceLedger
from kira.capabilities.knowledge.comparison.schemas import ComparisonInputError, Side
from kira.capabilities.knowledge.documents.ingestion.model import BlockKind
from kira.capabilities.knowledge.documents.pages import DocumentPages
from kira.capabilities.knowledge.documents.repository import DocumentRepository
from kira.capabilities.knowledge.documents.schemas import DocumentNotFoundError, PageUnreadableError
from kira.capabilities.knowledge.search.service import SearchDocuments
from kira.constants import DocumentStatus

type Services = tuple[DocumentRepository, SearchDocuments, DocumentPages]


class ComparisonTools:
    def __init__(
        self,
        owner: UUID,
        a: UUID,
        b: UUID,
        ledger: EvidenceLedger,
        services: Callable[[], AbstractAsyncContextManager[Services]],
    ):
        if a == b:
            raise ValueError("Select two different PDFs")
        self._pair = {"A": a, "B": b}
        self._owner = owner
        self._ledger = ledger
        self._services = services

    async def _owned(self, repo: DocumentRepository, side: Side) -> UUID:
        if side not in self._pair:
            raise ComparisonInputError("Select side A or B")
        doc_id = self._pair[side]
        doc = await repo.get_document(doc_id, user_id=self._owner)
        if doc is None or doc.status != DocumentStatus.COMPLETED.value or doc.file_type != "pdf":
            raise DocumentNotFoundError("Selected PDF is unavailable")
        return doc_id

    async def check_pair(self) -> None:
        async with self._services() as (repo, _, _):
            await self._owned(repo, "A")
            await self._owned(repo, "B")

    async def search_documents(self, side: Side, query: str) -> dict:
        """Search one selected PDF. Read the reported page to obtain numbered evidence."""
        if not query.strip() or len(query) > 1000:
            raise ComparisonInputError("Provide a query of 1 to 1000 characters")
        async with self._services() as (repo, search, _):
            doc_id = await self._owned(repo, side)
            self._ledger.reserve("search", side)
            hits = await search.execute(query, self._owner, document_id=doc_id, limit=4)
        passages = []
        intervals = []
        for hit in hits:
            if hit.document_id != str(doc_id):
                continue
            start, end = hit.page_start, hit.page_end
            if start is None:
                continue
            if end is None:
                end = start
            if 1 <= start <= end:
                passages.append({"text": hit.text[:1200], "page_start": start, "page_end": end})
                intervals.append((start, end))
        self._ledger.complete_search(side, intervals)
        return {"side": side, "passages": passages}

    async def read_document_page(self, side: Side, page: int) -> dict:
        """Read one 1-based PDF page. Cite the returned numeric source for each excerpt."""
        if page < 1:
            raise ComparisonInputError("Page numbers start at 1")
        async with self._services() as (repo, _, pages):
            doc_id = await self._owned(repo, side)
            self._ledger.reserve("read", side)
            try:
                content = await pages.read(doc_id, self._owner, page)
            except PageUnreadableError:
                self._ledger.complete_read(side, page, readable=False)
                raise
        blocks = []
        remaining = 12000
        truncated = False
        for block in content.blocks:
            if not remaining:
                truncated = True
                break
            excerpt = block.text[:remaining]
            remaining -= len(excerpt)
            truncated |= len(excerpt) < len(block.text)
            entry: dict = {"kind": block.kind.value, "text": excerpt}
            if block.kind not in (BlockKind.HEADER, BlockKind.FOOTER):
                entry["source"] = self._ledger.record(
                    side, doc_id, content.filename, replace(block, text=excerpt)
                )
            blocks.append(entry)
        self._ledger.complete_read(side, page, readable=True)
        return {
            "side": side,
            "filename": content.filename,
            "page": content.number,
            "blocks": blocks,
            "ocr_used": content.ocr_used,
            "ocr_confidence": content.ocr_confidence,
            "partial": truncated or bool(content.error),
        }
