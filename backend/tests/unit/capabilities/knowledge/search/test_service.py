import uuid
from typing import Any

from kira.capabilities.knowledge.search.service import RERANK_MAX_CHARS, SearchDocuments
from kira.providers.vector_store import ScoredChunk, SparseVector

USER = uuid.uuid4()


def _chunk(index: int, text: str, path: list[str]) -> ScoredChunk:
    return ScoredChunk(
        id=f"point-{index}",
        text=text,
        score=1 / (60 + index),
        payload={
            "document_id": "doc-1",
            "filename": "quy-che.pdf",
            "chunk_index": index,
            "section": index,
            "page_start": index + 1,
            "page_end": index + 1,
            "heading_path": path,
            "boxes": [{"page": index + 1, "bbox": [10.0, 20.0, 300.0, 40.0]}],
            "user_id": str(USER),
            "text": text,
        },
    )


class FakeEmbedding:
    async def embed(self, text: str) -> list[float]:
        return [0.5, 0.5]


class FakeStore:
    def __init__(self, chunks: list[ScoredChunk]) -> None:
        self.chunks, self.calls = chunks, []

    async def hybrid_search(self, **kwargs: Any) -> list[ScoredChunk]:
        self.calls.append(kwargs)
        return self.chunks


class FakeReranker:
    def __init__(self, scores: list[float] | None = None, error: Exception | None = None) -> None:
        self.scores, self.error, self.texts = scores, error, []

    async def rerank(self, query: str, texts: list[str]) -> list[float]:
        self.texts = texts
        if self.error:
            raise self.error
        return self.scores or []


CHUNKS = [
    _chunk(0, "Phạm vi điều chỉnh.", ["Chương I", "Điều 1. Phạm vi"]),
    _chunk(1, "Thời hạn giải quyết là 3 ngày.", ["Chương II", "Điều 5. Thời hạn"]),
    _chunk(2, "Hiệu lực thi hành.", []),
]


async def test_results_are_ordered_by_rerank_score_and_carry_citation_fields() -> None:
    store, reranker = FakeStore(CHUNKS), FakeReranker([0.1, 0.92, 0.3])
    search = SearchDocuments(FakeEmbedding(), store, reranker, candidates=40)

    hits = await search.execute("  thời hạn giải quyết ", limit=2)

    assert [hit.chunk_index for hit in hits] == [1, 2]
    top = hits[0]
    assert (top.filename, top.page_start, top.score, top.reranked) == ("quy-che.pdf", 2, 0.92, True)
    assert top.heading_path == ["Chương II", "Điều 5. Thời hạn"]
    assert top.boxes == [{"page": 2, "bbox": [10.0, 20.0, 300.0, 40.0]}]
    assert reranker.texts[1] == "Chương II > Điều 5. Thời hạn\nThời hạn giải quyết là 3 ngày."
    call = store.calls[0]
    assert "user_id" not in call and call["dense"] == [0.5, 0.5]  # the corpus is shared
    assert (call["limit"], call["prefetch_limit"]) == (12, 40)
    assert isinstance(call["sparse"], SparseVector) and call["sparse"].indices


async def test_reranker_failure_keeps_the_fused_order() -> None:
    search = SearchDocuments(FakeEmbedding(), FakeStore(CHUNKS), FakeReranker(error=RuntimeError()))

    hits = await search.execute("thời hạn", limit=3)

    assert [hit.chunk_index for hit in hits] == [0, 1, 2]
    assert not any(hit.reranked for hit in hits)


async def test_blank_query_or_no_candidates_returns_nothing() -> None:
    store = FakeStore([])
    search = SearchDocuments(FakeEmbedding(), store, FakeReranker())

    assert await search.execute("   ") == []
    assert store.calls == []
    assert await search.execute("thời hạn") == []


async def test_only_the_top_fused_candidates_are_reranked() -> None:
    reranker = FakeReranker([0.2, 0.9])
    search = SearchDocuments(
        FakeEmbedding(), FakeStore(CHUNKS), reranker, candidates=40, rerank_top=2
    )

    hits = await search.execute("thời hạn", limit=5)

    assert len(reranker.texts) == 2
    assert [hit.chunk_index for hit in hits] == [1, 0]


async def test_long_chunks_are_cut_for_the_reranker_but_returned_whole() -> None:
    article = "Điều 9. " + "Nội dung dài. " * 500
    reranker = FakeReranker([0.9])
    search = SearchDocuments(FakeEmbedding(), FakeStore([_chunk(9, article, ["Điều 9"])]), reranker)

    hits = await search.execute("nội dung", limit=5)

    assert reranker.texts == ["Điều 9\n" + article[:RERANK_MAX_CHARS]]
    assert hits[0].text == article
