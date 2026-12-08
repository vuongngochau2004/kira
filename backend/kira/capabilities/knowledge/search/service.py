"""Hybrid retrieval: dense + BM25 candidates fused in Qdrant, then reranked by a cross-encoder."""

import logging

from kira.capabilities.knowledge.search.schemas import SearchHit
from kira.capabilities.knowledge.search.sparse import encode_query
from kira.capabilities.knowledge.text import normalize_text
from kira.core.request_trace import record_search_call
from kira.providers.embedding import TEIEmbedding
from kira.providers.rerank import TEIReranker
from kira.providers.vector_store import QdrantVectorStore, ScoredChunk

logger = logging.getLogger(__name__)

DEFAULT_CANDIDATES = 40  # per retriever, before fusion
DEFAULT_RERANK_TOP = 12  # fused candidates sent to the cross-encoder (its cost grows with this)
# The reranker pads a batch to its longest text, so one long article slows every pair; the start of a
# chunk is enough to rank it.
RERANK_MAX_CHARS = 1000


def _rerank_text(chunk: ScoredChunk) -> str:
    path = " > ".join(chunk.payload.get("heading_path") or [])
    text = chunk.text[:RERANK_MAX_CHARS]
    return f"{path}\n{text}" if path else text


def _hit(chunk: ScoredChunk, score: float, reranked: bool) -> SearchHit:
    payload = chunk.payload
    return SearchHit(
        id=chunk.id,
        document_id=str(payload.get("document_id", "")),
        filename=str(payload.get("filename", "")),
        chunk_index=int(payload.get("chunk_index", 0)),
        section=int(payload.get("section", 0)),
        text=chunk.text,
        score=score,
        reranked=reranked,
        page_start=payload.get("page_start"),
        page_end=payload.get("page_end"),
        heading_path=list(payload.get("heading_path") or []),
        boxes=list(payload.get("boxes") or []),
        number=str(payload.get("number") or ""),
        title=str(payload.get("title") or ""),
        provision=str(payload.get("provision") or ""),
        status_name=str(payload.get("status_name") or ""),
        source_url=str(payload.get("source_url") or ""),
    )


class SearchDocuments:
    """Find the chunks of the legal corpus (documents in force) that best answer a query."""

    def __init__(
        self,
        embedding: TEIEmbedding,
        vector_store: QdrantVectorStore,
        reranker: TEIReranker,
        candidates: int = DEFAULT_CANDIDATES,
        rerank_top: int = DEFAULT_RERANK_TOP,
    ):
        self.embedding = embedding
        self.vector_store = vector_store
        self.reranker = reranker
        self.candidates = candidates
        self.rerank_top = rerank_top

    async def execute(self, query: str, limit: int = 8) -> list[SearchHit]:
        query = normalize_text(query)
        if not query:
            return []
        record_search_call()
        fused = await self.vector_store.hybrid_search(
            dense=await self.embedding.embed(query),
            sparse=encode_query(query),
            limit=self.rerank_top,
            prefetch_limit=self.candidates,
        )
        fused = fused[: self.rerank_top]
        if not fused:
            return []
        try:
            scores = await self.reranker.rerank(query, [_rerank_text(chunk) for chunk in fused])
            reranked = True
        except Exception:
            logger.warning("Reranking failed; keeping the fused order", exc_info=True)
            scores, reranked = [chunk.score for chunk in fused], False
        order = sorted(range(len(fused)), key=lambda index: scores[index], reverse=True)
        return [_hit(fused[index], scores[index], reranked) for index in order[:limit]]
