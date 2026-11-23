"""Hybrid retrieval: dense + BM25 candidates fused in Qdrant, then reranked by a cross-encoder."""

import logging
from uuid import UUID

from kira.core.text import normalize_text
from kira.providers.embedding import TEIEmbedding
from kira.providers.rerank import TEIReranker
from kira.providers.vector_store import QdrantVectorStore, ScoredChunk
from kira.search.schemas import SearchHit
from kira.search.sparse import encode_query

logger = logging.getLogger(__name__)

DEFAULT_CANDIDATES = 40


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
    )


class SearchDocuments:
    """Find the chunks of one user's documents that best answer a query."""

    def __init__(
        self,
        embedding: TEIEmbedding,
        vector_store: QdrantVectorStore,
        reranker: TEIReranker,
        candidates: int = DEFAULT_CANDIDATES,
    ):
        self.embedding = embedding
        self.vector_store = vector_store
        self.reranker = reranker
        self.candidates = candidates

    async def execute(self, query: str, user_id: UUID, limit: int = 8) -> list[SearchHit]:
        query = normalize_text(query)
        if not query:
            return []
        fused = await self.vector_store.hybrid_search(
            dense=await self.embedding.embed(query),
            sparse=encode_query(query),
            user_id=user_id,
            limit=self.candidates,
            prefetch_limit=self.candidates,
        )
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
