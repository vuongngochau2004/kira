import uuid
from unittest.mock import AsyncMock

import pytest
from qdrant_client import AsyncQdrantClient, models

from kira.providers.vector_store import (
    CollectionSchemaError,
    QdrantVectorStore,
    SparseVector,
    VectorDocument,
)

ADMIN = uuid.uuid4()


def _doc(
    document: str,
    index: int,
    dense: list[float],
    terms: dict[int, float],
    *,
    legal: bool = True,
    in_force: bool = True,
):
    payload = {"user_id": str(ADMIN), "document_id": document, "chunk_index": index}
    if legal:
        payload |= {"legal": True, "in_force": in_force}
    return VectorDocument(
        id=str(uuid.uuid4()),
        text=f"{document}-{index}",
        dense=dense,
        sparse=SparseVector(indices=list(terms), values=list(terms.values())),
        payload=payload,
    )


@pytest.fixture
async def store() -> QdrantVectorStore:
    store = QdrantVectorStore(
        client=AsyncQdrantClient(location=":memory:"), collection="test_chunks", dense_size=3
    )
    await store.upsert(
        [
            _doc("bo-luat", 0, [1.0, 0.0, 0.0], {11: 1.0}),
            _doc("bo-luat", 1, [0.0, 1.0, 0.0], {22: 1.0}),
            _doc("het-hieu-luc", 0, [1.0, 0.0, 0.0], {11: 1.0}, in_force=False),
            _doc("thu-vien-cu", 0, [1.0, 0.0, 0.0], {11: 1.0}, legal=False),
        ]
    )
    return store


async def test_hybrid_search_reads_only_legal_documents_in_force(store: QdrantVectorStore) -> None:
    hits = await store.hybrid_search(
        dense=[0.0, 1.0, 0.0],
        sparse=SparseVector(indices=[11], values=[1.0]),
        limit=5,
        prefetch_limit=10,
    )

    assert sorted(hit.text for hit in hits) == ["bo-luat-0", "bo-luat-1"]


async def test_hybrid_search_without_query_terms_uses_dense_only(store: QdrantVectorStore) -> None:
    hits = await store.hybrid_search(
        dense=[0.0, 1.0, 0.0], sparse=SparseVector([], []), limit=1, prefetch_limit=10
    )

    assert [hit.text for hit in hits] == ["bo-luat-1"]


async def test_the_legal_filter_applies_to_both_prefetches_and_fusion(monkeypatch) -> None:
    client = AsyncQdrantClient(location=":memory:")
    store = QdrantVectorStore(client=client, collection="pair", dense_size=3)
    await store.upsert([_doc("bo-luat", 0, [1.0, 0.0, 0.0], {11: 1.0})])
    query_points = AsyncMock(wraps=client.query_points)
    monkeypatch.setattr(client, "query_points", query_points)

    await store.hybrid_search([1.0, 0.0, 0.0], SparseVector([11], [1.0]), 5, 1)

    request = query_points.await_args.kwargs
    assert [prefetch.using for prefetch in request["prefetch"]] == ["dense", "sparse"]
    for scope in [request["query_filter"], *(item.filter for item in request["prefetch"])]:
        assert {condition.key: condition.match.value for condition in scope.must} == {
            "legal": True,
            "in_force": True,
        }


async def test_a_document_marked_out_of_force_leaves_search_without_reindexing(
    store: QdrantVectorStore,
) -> None:
    await store.set_payload("bo-luat", {"in_force": False})

    assert await store.hybrid_search([1.0, 0.0, 0.0], SparseVector([11], [1.0]), 5, 10) == []

    await store.set_payload("het-hieu-luc", {"in_force": True})
    hits = await store.hybrid_search([1.0, 0.0, 0.0], SparseVector([11], [1.0]), 5, 10)
    assert [hit.text for hit in hits] == ["het-hieu-luc-0"]


async def test_delete_document_removes_only_its_points(store: QdrantVectorStore) -> None:
    await store.delete_document("bo-luat")
    await store.set_payload("het-hieu-luc", {"in_force": True})

    hits = await store.hybrid_search([1.0, 0.0, 0.0], SparseVector([11], [1.0]), 5, 10)
    assert [hit.text for hit in hits] == ["het-hieu-luc-0"]


async def test_a_collection_without_named_vectors_is_rejected() -> None:
    client = AsyncQdrantClient(location=":memory:")
    await client.create_collection(
        "legacy", vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE)
    )
    store = QdrantVectorStore(client=client, collection="legacy", dense_size=3)

    with pytest.raises(CollectionSchemaError, match="reindex --recreate"):
        await store.ensure_collection()

    await store.recreate_collection()
    await store.upsert([_doc("moi", 0, [1.0, 0.0, 0.0], {5: 1.0})])
    hits = await store.hybrid_search([1.0, 0.0, 0.0], SparseVector([5], [1.0]), 5, 10)
    assert [hit.text for hit in hits] == ["moi-0"]
