"""Turn-local authority and coverage for documents and saved diagrams."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from uuid import UUID, uuid4

from kira.assistant.diagrams import DiagramBasis, DiagramReference, SavedDiagram
from kira.assistant.sources import DiagramSource, SourceRange
from kira.capabilities.knowledge.documents.reading import (
    OrderedEntry,
    ReadUnavailableError,
    StoredReading,
    ensure_readable,
)
from kira.db.models import Document

READ_BATCH_CHARS = 6000
TURN_CONTEXT_CHARS = 18000
MAX_READ_RANGES = 8


@dataclass
class OrderedRead:
    document: Document
    source: DiagramSource
    entries: list[OrderedEntry]
    gaps: list[int]
    index: int = 0
    offset: int = 0
    exposed: bool = False

    def batch(self) -> list[dict]:
        batch = []
        used = 0
        while self.index < len(self.entries) and used < READ_BATCH_CHARS and len(batch) < 64:
            entry = self.entries[self.index]
            piece = entry.text[self.offset : self.offset + min(2400, READ_BATCH_CHARS - used)]
            batch.append({**asdict(entry), "text": piece, "offset": self.offset})
            used += len(piece)
            self.offset += len(piece)
            if self.offset == len(entry.text):
                self.index += 1
                self.offset = 0
        return batch


class TurnScope:
    def __init__(
        self,
        documents: dict[UUID, Document],
        lookup_documents: Callable[[list[UUID]], Awaitable[dict[UUID, Document]]],
        load_document: Callable[[Document], Awaitable[StoredReading]],
        find_documents: Callable[[str], Awaitable[list[UUID]]],
        parents: dict[UUID, tuple[UUID, SavedDiagram]],
        selected_parent: DiagramReference | None,
        *,
        private_history: bool = False,
        more_parents: bool = False,
        history: list[dict[str, str]] | None = None,
    ):
        self.selected_documents = documents
        self.lookup_documents = lookup_documents
        self.load_document = load_document
        self.find_documents = find_documents
        self.parents = parents
        self.selected_parent = selected_parent
        self.more_parents = more_parents
        self.history = history
        self.exposed_private = bool(documents or parents or private_history)
        self.private = self.exposed_private
        self._discovered: dict[UUID, Document] = {}
        self._snapshots: dict[UUID, StoredReading] = {}
        self._reads: dict[UUID, OrderedRead] = {}
        self._cursors: dict[UUID, UUID] = {}
        self._loaded_parents: set[UUID] = set()
        self._read_problem: str | None = None
        self._failed_documents: dict[UUID, str] = {}
        self._discovery_attempted = False
        self._context_chars = 0
        self._read_lock = asyncio.Lock()

    @property
    def read_problem(self) -> str | None:
        return self._read_problem

    def discovery_fallback(self) -> tuple[bool, str] | None:
        if not self._discovery_attempted or self._reads:
            return None
        if not self._discovered:
            return False, "Chưa tìm thấy tài liệu phù hợp. Bạn có thể chọn tệp trong thư viện."
        if len(self._discovered) > 1:
            choices = "\n".join(f"- {item.filename}" for item in self._discovered.values())
            return True, f"Bạn muốn dùng tài liệu nào?\n{choices}"
        return None

    def model_context(self) -> str:
        if not (self.selected_documents or self.parents or self.more_parents):
            return ""
        data = {
            "selected_documents": self._descriptions(self.selected_documents),
            "saved_diagrams": [
                {
                    "message_id": str(message),
                    "version_id": str(version),
                    "parent_version_id": str(value.parent_version_id)
                    if value.parent_version_id
                    else None,
                    "title": value.graph.title,
                }
                for version, (message, value) in self.parents.items()
            ],
            "selected_parent": self.selected_parent.model_dump(mode="json")
            if self.selected_parent
            else None,
            "more_saved_diagrams": self.more_parents,
        }
        return json.dumps(data, ensure_ascii=False)

    @staticmethod
    def _descriptions(documents: dict[UUID, Document]) -> list[dict]:
        return [
            {
                "document_id": str(key),
                "filename": item.filename,
                "created_at": item.created_at.isoformat(),
            }
            for key, item in documents.items()
        ]

    async def discover(self, query: str) -> dict:
        if self.selected_documents:
            raise ReadUnavailableError("Hãy dùng tài liệu đã chọn cho lượt này.")
        self._discovery_attempted = True
        ids = await self.find_documents(query)
        found = await self.lookup_documents(ids)
        self._discovered = {item: found[item] for item in ids if item in found}
        return {"documents": self._descriptions(self._discovered)}

    def _charge(self, data: dict) -> dict:
        size = len(json.dumps(data, ensure_ascii=False))
        if self._context_chars + size > TURN_CONTEXT_CHARS:
            raise ReadUnavailableError("Đã hết dung lượng đọc. Hãy thu hẹp phạm vi cần xử lý.")
        self._context_chars += size
        return data

    async def _document(self, document_id: UUID) -> Document:
        document = (await self.lookup_documents([document_id])).get(document_id)
        if document is None:
            raise ReadUnavailableError("Không thể đọc tài liệu đã chọn.")
        ensure_readable(document)
        return document

    async def _start_read(self, document_id: UUID | None, span: SourceRange | None) -> UUID:
        authorized = self.selected_documents or self._discovered
        if document_id is None and len(authorized) == 1:
            document_id = next(iter(authorized))
        if document_id is None or document_id not in authorized:
            raise ReadUnavailableError("Hãy xác định tài liệu trong phạm vi của lượt này.")
        document = await self._document(document_id)
        if document_id not in self._snapshots:
            try:
                self._snapshots[document_id] = await self.load_document(document)
            except (FileNotFoundError, ValueError, TypeError, KeyError) as exc:
                raise ReadUnavailableError("Bản nội dung đã đọc không khả dụng.") from exc
        snapshot = self._snapshots[document_id]
        await self._document(document_id)
        if not snapshot.location_count:
            raise ReadUnavailableError("Tài liệu đã chọn không có nội dung đọc được.")
        scope = span or SourceRange(
            unit="page" if snapshot.model.paginated else "block",
            start=1,
            end=snapshot.location_count,
        )
        if len(self._reads) >= MAX_READ_RANGES:
            raise ReadUnavailableError("Đã hết số lượt đọc. Hãy thu hẹp phạm vi.")
        entries, gaps = snapshot.entries(scope)
        if not entries:
            raise ReadUnavailableError("Phạm vi đã chọn không có nội dung quy trình đọc được.")
        read_id = uuid4()
        source = DiagramSource(
            document_id=document_id,
            filename=document.filename,
            snapshot=snapshot.digest,
            range=scope,
        )
        self._reads[read_id] = OrderedRead(document, source, entries, gaps)
        return read_id

    async def read(
        self, document_id: UUID | None, span: SourceRange | None, cursor: UUID | None
    ) -> dict:
        async with self._read_lock:
            cursor_read = self._cursors.get(cursor) if cursor else None
            resolved = self._reads[cursor_read].document.id if cursor_read else document_id
            allowed = self.selected_documents or self._discovered
            if resolved is None and len(allowed) == 1:
                resolved = next(iter(allowed))
            try:
                result = await self._read(resolved, span, cursor)
            except ReadUnavailableError as exc:
                self._read_problem = str(exc)
                if resolved in allowed and resolved is not None:
                    self._failed_documents[resolved] = str(exc)
                raise
            if result["read_ref"] and resolved is not None:
                self._failed_documents.pop(resolved, None)
                if self._failed_documents:
                    self._read_problem = next(iter(self._failed_documents.values()))
            return result

    async def _read(
        self, document_id: UUID | None, span: SourceRange | None, cursor: UUID | None
    ) -> dict:
        if cursor is None:
            read_id = await self._start_read(document_id, span)
        else:
            resolved = self._cursors.pop(cursor, None)
            if resolved is None:
                raise ReadUnavailableError("Vị trí đọc tiếp đã hết hiệu lực.")
            read_id = resolved
        state = self._reads[read_id]
        await self._document(state.document.id)
        entries = state.batch()
        remaining = state.index < len(state.entries)
        next_cursor = uuid4() if remaining else None
        payload = self._charge(
            {
                "document_id": str(state.document.id),
                "filename": state.document.filename,
                "range": state.source.range.model_dump(mode="json"),
                "entries": entries,
                "missing_pages": state.gaps[:50],
                "missing_page_count": len(state.gaps),
                "next_cursor": str(next_cursor) if next_cursor else None,
                "remaining_from": state.entries[state.index].location if remaining else None,
                "read_ref": str(read_id) if not remaining and not state.gaps else None,
            }
        )
        if next_cursor is not None:
            self._cursors[next_cursor] = read_id
        elif not state.gaps:
            state.exposed = True
        if state.gaps:
            pages = ", ".join(map(str, state.gaps[:10]))
            self._read_problem = f"Chưa đọc đủ tài liệu. Thiếu nội dung ở trang {pages}."
        elif remaining:
            self._read_problem = "Chưa đọc hết phạm vi tài liệu đã chọn."
        elif all(read.exposed for read in self._reads.values()):
            self._read_problem = None
        return payload

    def load_parent(self, reference: DiagramReference) -> dict:
        entry = self.parents.get(reference.version_id)
        if entry is None or entry[0] != reference.message_id:
            raise ReadUnavailableError("Phiên bản sơ đồ không khả dụng trong lượt này.")
        payload = self._charge(entry[1].model_dump(mode="json", by_alias=True))
        self._loaded_parents.add(reference.version_id)
        return payload

    async def diagram_sources(
        self, basis: DiagramBasis | None
    ) -> tuple[UUID | None, list[DiagramSource]]:
        if basis is None and (
            self.selected_documents or self.parents or self._reads or self._discovery_attempted
        ):
            raise ReadUnavailableError("Hãy khai báo rõ nguồn hoặc phiên bản cha của sơ đồ.")
        if basis is None:
            return None, []
        if self.selected_parent and basis.parent_version_id != self.selected_parent.version_id:
            raise ReadUnavailableError("Hãy dùng đúng phiên bản sơ đồ đã chọn.")
        if basis.kind == "message" and (self._reads or self._read_problem or self._loaded_parents):
            raise ReadUnavailableError("Hãy liên kết kết quả với nội dung hoặc sơ đồ đã đọc.")

        inherited = []
        if basis.parent_version_id is not None:
            if basis.parent_version_id not in self._loaded_parents:
                raise ReadUnavailableError("Cần đọc đúng phiên bản sơ đồ cha trước khi sửa.")
            inherited = self.parents[basis.parent_version_id][1].source_refs
        used = []
        for ref in dict.fromkeys(basis.reads):
            read = self._reads.get(ref)
            if not read or not read.exposed:
                raise ReadUnavailableError("Chưa đọc đủ phạm vi tài liệu để vẽ sơ đồ hoàn chỉnh.")
            await self._document(read.document.id)
            used.append(read.source)
        if self._failed_documents or any(not item.exposed for item in self._reads.values()):
            raise ReadUnavailableError(self._read_problem or "Chưa đọc đủ tài liệu.")
        return basis.parent_version_id, list(dict.fromkeys([*inherited, *used]))
