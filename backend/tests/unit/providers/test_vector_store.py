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

ALICE, BOB = uuid.uuid4(), uuid.uuid4()


def _doc(user: uuid.UUID, document: str, index: int, dense: list[float], terms: dict[int, float]):
    return VectorDocument(
        id=str(uuid.uuid4()),
        text=f"{document}-{index}",
        dense=dense,
        sparse=SparseVector(indices=list(terms), values=list(terms.values())),
        payload={"user_id": str(user), "document_id": document, "chunk_index": index},
    )


@pytest.fixture
async def store() -> QdrantVectorStore:
    store = QdrantVectorStore(
        client=AsyncQdrantClient(location=":memory:"), collection="test_chunks", dense_size=3
    )
    await store.upsert(
        [
            _doc(ALICE, "quy-che", 0, [1.0, 0.0, 0.0], {11: 1.0}),
            _doc(ALICE, "quy-che", 1, [0.0, 1.0, 0.0], {22: 1.0}),
            _doc(BOB, "bao-cao", 0, [1.0, 0.0, 0.0], {11: 1.0}),
        ]
    )
    return store


async def test_hybrid_search_fuses_dense_and_sparse_within_one_user(
    store: QdrantVectorStore,
) -> None:
    hits = await store.hybrid_search(
        dense=[0.0, 1.0, 0.0],
        sparse=SparseVector(indices=[11], values=[1.0]),
        user_id=ALICE,
        limit=5,
        prefetch_limit=10,
    )

    assert {hit.payload["user_id"] for hit in hits} == {str(ALICE)}
    assert sorted(hit.text for hit in hits) == ["quy-che-0", "quy-che-1"]


async def test_hybrid_search_without_query_terms_uses_dense_only(store: QdrantVectorStore) -> None:
    hits = await store.hybrid_search(
        dense=[0.0, 1.0, 0.0],
        sparse=SparseVector([], []),
        user_id=ALICE,
        limit=1,
        prefetch_limit=10,
    )

    assert [hit.text for hit in hits] == ["quy-che-1"]


async def test_scoped_search_filters_both_prefetches_and_fusion(monkeypatch) -> None:
    client = AsyncQdrantClient(location=":memory:")
    store = QdrantVectorStore(client=client, collection="pair", dense_size=3)
    selected = uuid.uuid4()
    await store.upsert(
        [
            _doc(ALICE, str(selected), 0, [0.0, 1.0, 0.0], {11: 0.1}),
            _doc(ALICE, "other-version", 0, [1.0, 0.0, 0.0], {11: 1.0}),
            _doc(BOB, str(selected), 1, [1.0, 0.0, 0.0], {11: 1.0}),
        ]
    )
    query_points = AsyncMock(wraps=client.query_points)
    monkeypatch.setattr(client, "query_points", query_points)

    hits = await store.hybrid_search(
        [1.0, 0.0, 0.0], SparseVector([11], [1.0]), ALICE, 5, 1, document_id=selected
    )

    assert [hit.text for hit in hits] == [f"{selected}-0"]
    request = query_points.await_args.kwargs
    assert [prefetch.using for prefetch in request["prefetch"]] == ["dense", "sparse"]
    for scope in [request["query_filter"], *(item.filter for item in request["prefetch"])]:
        assert {condition.key: condition.match.value for condition in scope.must} == {
            "user_id": str(ALICE),
            "document_id": str(selected),
        }


async def test_delete_document_removes_only_its_points(store: QdrantVectorStore) -> None:
    await store.delete_document("quy-che")

    alice = await store.hybrid_search([1.0, 0.0, 0.0], SparseVector([11], [1.0]), ALICE, 5, 10)
    bob = await store.hybrid_search([1.0, 0.0, 0.0], SparseVector([11], [1.0]), BOB, 5, 10)
    assert alice == [] and [hit.text for hit in bob] == ["bao-cao-0"]


async def test_a_collection_without_named_vectors_is_rejected() -> None:
    client = AsyncQdrantClient(location=":memory:")
    await client.create_collection(
        "legacy", vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE)
    )
    store = QdrantVectorStore(client=client, collection="legacy", dense_size=3)

    with pytest.raises(CollectionSchemaError, match="reindex --recreate"):
        await store.ensure_collection()

    await store.recreate_collection()
    await store.upsert([_doc(ALICE, "moi", 0, [1.0, 0.0, 0.0], {5: 1.0})])
    hits = await store.hybrid_search([1.0, 0.0, 0.0], SparseVector([5], [1.0]), ALICE, 5, 10)
    assert [hit.text for hit in hits] == ["moi-0"]


async def test_attachment_search_combines_owner_and_selected_files(
    store: QdrantVectorStore,
) -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    await store.upsert(
        [
            _doc(owner, str(doc), 0, [1.0, 0.0, 0.0], {11: 1.0})
            for owner, doc in [(ALICE, first), (ALICE, second), (BOB, first)]
        ]
    )
    hits = await store.hybrid_search(
        [1.0, 0.0, 0.0], SparseVector([11], [1.0]), ALICE, 10, 10, document_ids=[first, second]
    )
    assert sorted(hit.payload["document_id"] for hit in hits) == sorted([str(first), str(second)])
    assert all(hit.payload["user_id"] == str(ALICE) for hit in hits)
