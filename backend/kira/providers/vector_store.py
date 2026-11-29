"""Qdrant collection of document chunks with a dense and a sparse (BM25) vector per chunk."""

import logging
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from qdrant_client import AsyncQdrantClient, models

from kira.config import settings

logger = logging.getLogger(__name__)

DENSE = "dense"
SPARSE = "sparse"
_KEYWORD_FIELDS = ("user_id", "document_id")


class CollectionSchemaError(RuntimeError):
    """The collection exists with another layout (e.g. created before hybrid search)."""


@dataclass(frozen=True)
class SparseVector:
    indices: list[int]
    values: list[float]


@dataclass(frozen=True)
class VectorDocument:
    """One chunk to store: its text, both vectors and the payload used for filtering and citations."""

    id: str
    text: str
    dense: list[float]
    sparse: SparseVector
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ScoredChunk:
    id: str
    text: str
    score: float
    payload: dict[str, Any]


def _search_filter(
    user_id: UUID | str, document_id: UUID | str | None, document_ids: list[UUID] | None = None
) -> models.Filter:
    conditions = [models.FieldCondition(key="user_id", match=models.MatchValue(value=str(user_id)))]
    if document_id is not None:
        conditions.append(
            models.FieldCondition(
                key="document_id", match=models.MatchValue(value=str(document_id))
            )
        )
    if document_ids:
        conditions.append(
            models.FieldCondition(
                key="document_id", match=models.MatchAny(any=[str(item) for item in document_ids])
            )
        )
    return models.Filter(must=conditions)


class QdrantVectorStore:
    """Async access to the chunk collection; the collection is created on first use."""

    def __init__(
        self,
        client: AsyncQdrantClient | None = None,
        collection: str | None = None,
        dense_size: int | None = None,
    ):
        self._client = client or AsyncQdrantClient(
            host=settings.qdrant_host, port=settings.qdrant_port, timeout=60
        )
        self._collection = collection or settings.qdrant_collection
        self._dense_size = dense_size or settings.qdrant_vector_dim
        self._ready = False

    async def ensure_collection(self) -> None:
        if self._ready:
            return
        if await self._client.collection_exists(self._collection):
            await self._check_schema()
        else:
            await self._create()
        self._ready = True

    async def recreate_collection(self) -> None:
        """Drop the collection (all vectors) and create it with the current layout."""
        if await self._client.collection_exists(self._collection):
            await self._client.delete_collection(self._collection)
        await self._create()
        self._ready = True

    async def _create(self) -> None:
        await self._client.create_collection(
            self._collection,
            vectors_config={
                DENSE: models.VectorParams(size=self._dense_size, distance=models.Distance.COSINE)
            },
            sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        for name in _KEYWORD_FIELDS:
            await self._client.create_payload_index(
                self._collection, field_name=name, field_schema=models.PayloadSchemaType.KEYWORD
            )
        logger.info("Created Qdrant collection %s", self._collection)

    async def _check_schema(self) -> None:
        params = (await self._client.get_collection(self._collection)).config.params
        dense = params.vectors.get(DENSE) if isinstance(params.vectors, dict) else None
        sparse = (params.sparse_vectors or {}).get(SPARSE)
        if dense is None or sparse is None or dense.size != self._dense_size:
            raise CollectionSchemaError(
                f"Qdrant collection '{self._collection}' has an old layout; run "
                "`python -m kira.capabilities.knowledge.documents.cli reindex --recreate` to rebuild it"
            )

    async def upsert(self, documents: list[VectorDocument]) -> None:
        if not documents:
            return
        await self.ensure_collection()
        points = [
            models.PointStruct(
                id=document.id,
                vector={
                    DENSE: document.dense,
                    SPARSE: models.SparseVector(
                        indices=document.sparse.indices, values=document.sparse.values
                    ),
                },
                payload={**document.payload, "text": document.text},
            )
            for document in documents
        ]
        await self._client.upsert(self._collection, points=points)

    async def delete_document(self, document_id: UUID | str) -> None:
        await self.ensure_collection()
        await self._client.delete(
            self._collection,
            points_selector=models.Filter(
                must=[
                    models.FieldCondition(
                        key="document_id", match=models.MatchValue(value=str(document_id))
                    )
                ]
            ),
        )

    async def hybrid_search(
        self,
        dense: list[float],
        sparse: SparseVector,
        user_id: UUID | str,
        limit: int,
        prefetch_limit: int,
        document_id: UUID | str | None = None,
        document_ids: list[UUID] | None = None,
    ) -> list[ScoredChunk]:
        """Fuse dense and sparse candidates for an owner and optional document."""
        await self.ensure_collection()
        scope = _search_filter(user_id, document_id, document_ids)
        prefetch = [models.Prefetch(query=dense, using=DENSE, limit=prefetch_limit, filter=scope)]
        if sparse.indices:
            prefetch.append(
                models.Prefetch(
                    query=models.SparseVector(indices=sparse.indices, values=sparse.values),
                    using=SPARSE,
                    limit=prefetch_limit,
                    filter=scope,
                )
            )
        response = await self._client.query_points(
            self._collection,
            prefetch=prefetch,
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=scope,
            limit=limit,
            with_payload=True,
        )
        return [
            ScoredChunk(
                id=str(point.id),
                text=str((point.payload or {}).get("text", "")),
                score=point.score,
                payload=point.payload or {},
            )
            for point in response.points
        ]

    async def health_check(self) -> bool:
        try:
            await self._client.get_collections()
        except Exception:
            return False
        return True
