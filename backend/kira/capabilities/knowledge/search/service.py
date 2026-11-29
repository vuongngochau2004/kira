"""Hybrid retrieval: dense + BM25 candidates fused in Qdrant, then reranked by a cross-encoder."""

import logging
from uuid import UUID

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


def _rerank_text(chunk: ScoredChunk) -> str:
    path = " > ".join(chunk.payload.get("heading_path") or [])
    return f"{path}\n{chunk.text}" if path else chunk.text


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
    )


class SearchDocuments:
    """Find the chunks of one user's documents that best answer a query."""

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

    async def execute(
        self,
        query: str,
        user_id: UUID,
        limit: int = 8,
        *,
        document_id: UUID | None = None,
        document_ids: list[UUID] | None = None,
    ) -> list[SearchHit]:
        query = normalize_text(query)
        if not query:
            return []
        record_search_call()
        scope = {"document_ids": document_ids} if document_ids else {}
        fused = await self.vector_store.hybrid_search(
            dense=await self.embedding.embed(query),
            sparse=encode_query(query),
            user_id=user_id,
            document_id=document_id,
            limit=self.rerank_top,
            prefetch_limit=self.candidates,
            **scope,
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
